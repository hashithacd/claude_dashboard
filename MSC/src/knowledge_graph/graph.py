"""Carrier-first denial knowledge graph.

Scope: claims already flagged as denied. Paid claims never enter the graph and are never scored.

Graph structure (all counts come from the training window, optionally time-decayed):
    Carrier                      -DENIED_WITH-> Reason
    Carrier+Diagnosis            -DENIED_WITH-> Reason
    Carrier+Provider             -DENIED_WITH-> Reason
    Carrier+Diagnosis+Provider   -DENIED_WITH-> Reason
    (the same four context nodes also point to Action)
    Reason                       -LED_TO->      Action
    Reason                       -IN_GROUP->    Group (CO, PR, OA, ...)
    Carrier                      -SIMILAR_TO->  Carrier   (optional, from a graph embedding)

Prediction drills down from the carrier. Each level is a Dirichlet back-off toward the level above:
    p_carrier = (n_carrier(y) + m * parent(y)) / (n_carrier + m)
    p_context = (n_context(y) + m * p_carrier(y)) / (n_context + m)
The parent of a carrier is the hospital prior, or, when enabled, the evidence of similar carriers and / or carrier counts shared
by other hospitals. A node with little evidence stays close to its parent, and no label is ever merged or dropped.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from scipy import sparse

LEVELS = {
    'carrier': ['carrier_name'],
    'carrier_dx': ['carrier_name', 'diagnosis_code'],
    'carrier_prov': ['carrier_name', 'provider_id'],
    'carrier_dx_prov': ['carrier_name', 'diagnosis_code', 'provider_id'],
}
PATHS = ('carrier', 'carrier_dx', 'carrier_prov', 'carrier_dx_prov', 'poe')
ACTION_MODES = ('direct', 'via_reason', 'combined', 'known_reason')
REQUIRED = ('carrier_name', 'denial_reason', 'denial_category')
MISSING = '__missing__'
TARGETS = ('reason', 'action')


@dataclass
class Suggestion:
    table: pd.DataFrame
    evidence: dict
    low_support: bool
    note: str = ''


@dataclass
class SharedCounts:
    """What one hospital (or the server) shares: carrier-level reason and action counts only.

    No claim rows, no diagnosis or provider context, no dates. Cells below min_count are suppressed. Optional Laplace noise is
    added to the observed cells only, so it hides exact counts but is NOT a formal differential-privacy guarantee.
    """
    carriers: pd.Index
    reasons: pd.Index
    actions: pd.Index
    reason: sparse.csr_matrix
    action: sparse.csr_matrix
    n_sources: int = 1
    min_count: float = 0.0
    noise: float = 0.0

    @staticmethod
    def merge(items: list['SharedCounts']) -> 'SharedCounts':
        if not items:
            raise ValueError('nothing to merge')
        first = items[0]
        for it in items[1:]:
            if not (it.reasons.equals(first.reasons) and it.actions.equals(first.actions)):
                raise ValueError('shared counts must use the same reason and action vocabulary')
        carriers = first.carriers
        for it in items[1:]:
            carriers = carriers.union(it.carriers)
        out = {}
        for t in TARGETS:
            total = None
            for it in items:
                m = getattr(it, t).tocoo()
                rows = carriers.get_indexer(it.carriers)[m.row]
                part = sparse.csr_matrix((m.data, (rows, m.col)), shape=(len(carriers), m.shape[1]))
                total = part if total is None else total + part
            out[t] = total.tocsr()
        return SharedCounts(carriers, first.reasons, first.actions, out['reason'], out['action'], sum(i.n_sources for i in items),
                            max(i.min_count for i in items), max(i.noise for i in items))

    def summary(self) -> dict:
        return {'carriers': len(self.carriers), 'reason_cells': int(self.reason.nnz), 'action_cells': int(self.action.nnz),
                'claims_represented': float(self.reason.sum()), 'sources': self.n_sources,
                'min_count': self.min_count, 'noise': self.noise}


def reason_group(code: str) -> str:
    m = re.match(r'[A-Za-z]+', str(code))
    return m.group(0) if m else 'UNK'


def _row_normalise_log(B: sparse.csr_matrix) -> sparse.csr_matrix:
    B = B.copy().astype('float64')
    B.data = np.log1p(B.data)
    norm = np.sqrt(np.asarray(B.multiply(B).sum(1)).ravel())
    norm[norm == 0] = 1.0
    return (sparse.diags(1.0 / norm) @ B).tocsr()


class DenialGraph:
    def __init__(self, smoothing: float = 10.0, min_support: int = 20, half_life_days: float | None = None,
                 group_backoff: bool = False, path: str = 'poe', similar_carriers: int = 0,
                 neighbour_temperature: float = 0.1, min_neighbour_claims: int = 30, embedding_dim: int = 32,
                 shared_smoothing: float | None = None):
        if path not in PATHS:
            raise ValueError(f'path must be one of {PATHS}')
        self.smoothing, self.min_support = float(smoothing), int(min_support)
        self.half_life_days, self.group_backoff, self.path = half_life_days, group_backoff, path
        self.similar_carriers, self.neighbour_temperature = int(similar_carriers), float(neighbour_temperature)
        self.min_neighbour_claims, self.embedding_dim = int(min_neighbour_claims), int(embedding_dim)
        self.shared_smoothing = shared_smoothing
        self.descriptions: dict[str, str] = {}
        self.shared_: SharedCounts | None = None
        self._shared_mats: dict | None = None
        self._nb = None
        self._nb_cache: dict = {}
        self._fitted = False

    # ------------------------------------------------------------------ building
    def fit(self, claims: pd.DataFrame, as_of=None, reasons=None, actions=None) -> 'DenialGraph':
        """Build the graph from denied claims. reasons / actions fix the label vocabulary (needed to share counts)."""
        missing = [c for c in REQUIRED if c not in claims.columns]
        if missing:
            raise ValueError(f'claims is missing columns: {missing}')
        df = claims.copy()
        for c in ('diagnosis_code', 'provider_id'):
            if c not in df.columns:
                df[c] = MISSING
        for c in ('carrier_name', 'diagnosis_code', 'provider_id', 'denial_reason', 'denial_category'):
            df[c] = df[c].astype(str)
        self.reasons_ = pd.Index(reasons) if reasons is not None else pd.Index(df.denial_reason.value_counts().index)
        self.actions_ = pd.Index(actions) if actions is not None else pd.Index(df.denial_category.value_counts().index)
        yr = self.reasons_.get_indexer(df.denial_reason)
        ya = self.actions_.get_indexer(df.denial_category)
        if (yr < 0).any() or (ya < 0).any():
            raise ValueError('claims contain labels that are not in the supplied vocabulary')
        w = self._weights(df, as_of)
        self._index, self._C = {}, {'reason': {}, 'action': {}}
        for name, cols in LEVELS.items():
            codes = df.groupby(cols, sort=False).ngroup().to_numpy()
            uniq = df.drop_duplicates(cols)[cols]
            self._index[name] = pd.Index(uniq[cols[0]]) if len(cols) == 1 else pd.MultiIndex.from_frame(uniq)
            n = len(self._index[name])
            for target, y, K in (('reason', yr, len(self.reasons_)), ('action', ya, len(self.actions_))):
                self._C[target][name] = sparse.csr_matrix((w, (codes, y)), shape=(n + 1, K))   # last row = unseen node
        self.p0_ = {}
        for target, y, K in (('reason', yr, len(self.reasons_)), ('action', ya, len(self.actions_))):
            tot = np.bincount(y, weights=w, minlength=K)
            self.p0_[target] = (tot + 0.01) / (tot.sum() + 0.01 * K)
        self._r2a = sparse.csr_matrix((w, (yr, ya)), shape=(len(self.reasons_), len(self.actions_)))
        groups = [reason_group(r) for r in self.reasons_]
        self.groups_ = pd.Index(list(dict.fromkeys(groups)))
        self._group_of = self.groups_.get_indexer(groups)
        self._G = sparse.csr_matrix((np.ones(len(groups)), (np.arange(len(groups)), self._group_of)),
                                    shape=(len(groups), len(self.groups_)))
        self.n_claims_ = int(len(df))
        cd = pd.DataFrame({'carrier_name': df.carrier_name})
        agg = {'claims': ('carrier_name', 'size')}
        if 'service_date' in df.columns:
            cd['d'] = pd.to_datetime(df.service_date)
            agg.update(first_seen=('d', 'min'), last_seen=('d', 'max'))
        self.carriers_ = cd.groupby('carrier_name').agg(**agg).sort_values('claims', ascending=False)
        self.shared_, self._shared_mats, self._nb, self._nb_cache = None, None, None, {}
        if self.similar_carriers > 0:
            self._build_neighbours(df, w)
        self._fitted = True
        return self

    def _weights(self, df, as_of):
        if not self.half_life_days:
            return np.ones(len(df), 'float64')
        if 'service_date' not in df.columns:
            raise ValueError('half_life_days needs a service_date column')
        d = pd.to_datetime(df.service_date)
        ref = pd.to_datetime(as_of) if as_of is not None else d.max()
        age = (ref - d).dt.days.clip(lower=0).to_numpy()
        return 0.5 ** (age / self.half_life_days)

    # ------------------------------------------------------------------ carrier similarity (graph embedding)
    def _build_neighbours(self, df: pd.DataFrame, w: np.ndarray) -> None:
        """Embed carriers by factorising their links to reasons, actions, diagnoses and providers; keep k nearest carriers."""
        from sklearn.decomposition import TruncatedSVD
        car = self._index['carrier']
        n = len(car)
        cid = car.get_indexer(df.carrier_name)
        blocks = [self._C['reason']['carrier'][:n], self._C['action']['carrier'][:n]]
        for col in ('diagnosis_code', 'provider_id'):
            codes, _ = pd.factorize(df[col])
            blocks.append(sparse.csr_matrix((w, (cid, codes)), shape=(n, codes.max() + 1)))
        M = sparse.hstack([_row_normalise_log(b) for b in blocks]).tocsr()
        claims = np.asarray(self._C['reason']['carrier'][:n].sum(1)).ravel()
        elig = np.where(claims >= self.min_neighbour_claims)[0]
        k = min(self.similar_carriers, len(elig) - 1)
        if k < 1:
            return
        dim = int(min(self.embedding_dim, M.shape[1] - 1, n - 1))
        E = TruncatedSVD(dim, random_state=0).fit_transform(M)
        E = E / np.maximum(np.linalg.norm(E, axis=1, keepdims=True), 1e-12)
        S = E @ E[elig].T
        S[elig, np.arange(len(elig))] = -np.inf                       # a carrier is never its own neighbour
        top = np.argpartition(-S, k - 1, axis=1)[:, :k]
        sims = np.take_along_axis(S, top, 1)
        wts = np.exp((sims - sims.max(1, keepdims=True)) / self.neighbour_temperature)
        wts /= wts.sum(1, keepdims=True)
        W = sparse.csr_matrix((wts.ravel(), (np.repeat(np.arange(n), k), elig[top].ravel())), shape=(n, n))
        self._nb = {'W': W, 'idx': elig[top], 'sims': sims, 'k': k}

    def _nb_base(self, target: str, m: float) -> np.ndarray:
        key = (target, round(float(m), 6))
        if key not in self._nb_cache:
            n = len(self._index['carrier'])
            N = self._C[target]['carrier'][:n].toarray()
            Pc = (N + m * self.p0_[target]) / (N.sum(1, keepdims=True) + m)
            self._nb_cache[key] = np.vstack([self._nb['W'] @ Pc, self.p0_[target]])    # last row: unseen carrier -> prior
        return self._nb_cache[key]

    def similar_to(self, carrier: str, top: int = 5) -> pd.DataFrame:
        """The carriers whose denial behaviour is closest to this one (empty if similarity is off or the carrier is unknown)."""
        self._check()
        cols = ['carrier', 'similarity', 'claims']
        if self._nb is None:
            return pd.DataFrame(columns=cols)
        i = self._index['carrier'].get_indexer([str(carrier)])[0]
        if i < 0:
            return pd.DataFrame(columns=cols)
        order = np.argsort(-self._nb['sims'][i])[:top]
        names = self._index['carrier'][self._nb['idx'][i][order]]
        return pd.DataFrame({'carrier': names, 'similarity': self._nb['sims'][i][order],
                             'claims': self.carriers_.reindex(names).claims.to_numpy()})

    # ------------------------------------------------------------------ federation
    def share_counts(self, min_count: float = 0.0, noise: float = 0.0, seed: int = 0) -> SharedCounts:
        """Carrier-level counts to send to a server. Cells below min_count are dropped; noise is Laplace on observed cells."""
        self._check()
        rng = np.random.RandomState(seed)
        n = len(self._index['carrier'])
        mats = {}
        for t in TARGETS:
            coo = self._C[t]['carrier'][:n].tocoo()
            data = coo.data.copy()
            if noise > 0:
                data = data + rng.laplace(0.0, noise, size=len(data))
            keep = data >= (min_count if min_count > 0 else 1e-9)
            mats[t] = sparse.csr_matrix((data[keep], (coo.row[keep], coo.col[keep])), shape=(n, coo.shape[1]))
        return SharedCounts(self._index['carrier'], self.reasons_, self.actions_, mats['reason'], mats['action'], 1,
                            float(min_count), float(noise))

    def set_shared(self, shared: SharedCounts | None) -> 'DenialGraph':
        """Use counts shared by other hospitals as the parent prior of the local carrier node."""
        self._check()
        self._nb_cache = {}
        if shared is None:
            self.shared_, self._shared_mats = None, None
            return self
        if not (shared.reasons.equals(self.reasons_) and shared.actions.equals(self.actions_)):
            raise ValueError('shared counts use a different label vocabulary: fit with the common reasons= and actions=')
        zero = lambda K: sparse.csr_matrix((1, K))
        self.shared_ = shared
        self._shared_mats = {'reason': sparse.vstack([shared.reason, zero(shared.reason.shape[1])]).tocsr(),
                             'action': sparse.vstack([shared.action, zero(shared.action.shape[1])]).tocsr()}
        return self

    def _shared_parent(self, target: str, enc: dict, m: float) -> np.ndarray:
        ms = float(self.shared_smoothing) if self.shared_smoothing else m
        Ns = self._shared_mats[target][enc['shared']].toarray()
        return (Ns + ms * self.p0_[target]) / (Ns.sum(1, keepdims=True) + ms)

    # ------------------------------------------------------------------ prediction
    def _encode(self, q: pd.DataFrame) -> dict:
        q = q.copy()
        for c in ('diagnosis_code', 'provider_id'):
            if c not in q.columns:
                q[c] = MISSING
        enc = {}
        for name, cols in LEVELS.items():
            idx = self._index[name]
            keys = q[cols[0]].astype(str) if len(cols) == 1 else pd.MultiIndex.from_frame(q[cols].astype(str))
            ids = idx.get_indexer(keys)
            enc[name] = np.where(ids < 0, len(idx), ids)            # unseen -> zero row
        if self.shared_ is not None:
            ids = self.shared_.carriers.get_indexer(q['carrier_name'].astype(str))
            enc['shared'] = np.where(ids < 0, len(self.shared_.carriers), ids)
        return enc

    def _level(self, target, name, enc, Pprev, m):
        N = self._C[target][name][enc[name]].toarray()
        return (N + m * Pprev) / (N.sum(1, keepdims=True) + m)

    def _carrier_level(self, target, enc, m):
        n = len(enc['carrier'])
        P0 = np.tile(self.p0_[target], (n, 1))
        N = self._C[target]['carrier'][enc['carrier']].toarray()
        parents = []
        if self.shared_ is not None:
            parents.append(self._shared_parent(target, enc, m))
        if self._nb is not None:
            parents.append(self._nb_base(target, m)[enc['carrier']])
        if parents:
            base = np.mean(parents, axis=0)
        elif target == 'reason' and self.group_backoff:
            Ng = (self._G.T @ N.T).T
            Pg0 = self.p0_['reason'] @ self._G.toarray()
            Pg1 = (Ng + m * Pg0) / (Ng.sum(1, keepdims=True) + m)
            base = Pg1[:, self._group_of] * P0 / np.maximum(Pg0[self._group_of], 1e-12)
        else:
            base = P0
        return (N + m * base) / (N.sum(1, keepdims=True) + m)

    def _context(self, target, enc, m):
        P1 = self._carrier_level(target, enc, m)
        p = self.path
        if p == 'carrier':
            return P1
        if p == 'carrier_dx':
            return self._level(target, 'carrier_dx', enc, P1, m)
        if p == 'carrier_prov':
            return self._level(target, 'carrier_prov', enc, P1, m)
        if p == 'carrier_dx_prov':
            return self._level(target, 'carrier_dx_prov', enc, self._level(target, 'carrier_dx', enc, P1, m), m)
        Pd, Pp = self._level(target, 'carrier_dx', enc, P1, m), self._level(target, 'carrier_prov', enc, P1, m)
        P = Pd * Pp / np.maximum(P1, 1e-12)                          # product of experts
        return P / P.sum(1, keepdims=True)

    def _p_action_given_reason(self, m):
        R = self._r2a.toarray()
        return (R + m * self.p0_['action']) / (R.sum(1, keepdims=True) + m)

    def predict_proba(self, q: pd.DataFrame, target: str = 'reason', action_mode: str = 'direct',
                      smoothing: float | None = None, chunk: int = 4000) -> np.ndarray:
        self._check()
        m = self.smoothing if smoothing is None else float(smoothing)
        if target == 'action' and action_mode not in ACTION_MODES:
            raise ValueError(f'action_mode must be one of {ACTION_MODES}')
        out = []
        for i in range(0, len(q), chunk):
            part = q.iloc[i:i + chunk]
            enc = self._encode(part)
            if target == 'reason' or action_mode == 'direct':
                out.append(self._context(target, enc, m))
                continue
            Pa = self._context('action', enc, m)
            if action_mode == 'known_reason':
                ids = self.reasons_.get_indexer(part['denial_reason'].astype(str))
                Par = self._p_action_given_reason(m)
                via = np.where((ids >= 0)[:, None], Par[np.maximum(ids, 0)], self.p0_['action'])
            else:
                via = self._context('reason', enc, m) @ self._p_action_given_reason(m)
            if action_mode == 'via_reason':
                out.append(via / via.sum(1, keepdims=True))
            else:
                P = Pa * via / np.maximum(self.p0_['action'], 1e-12)
                out.append(P / P.sum(1, keepdims=True))
        return np.vstack(out) if out else np.zeros((0, len(self.reasons_ if target == 'reason' else self.actions_)))

    def log_loss(self, q: pd.DataFrame, target: str = 'reason', smoothing: float | None = None) -> float:
        P = self.predict_proba(q, target, smoothing=smoothing)
        classes = self.reasons_ if target == 'reason' else self.actions_
        col = 'denial_reason' if target == 'reason' else 'denial_category'
        y = classes.get_indexer(q[col].astype(str))
        ok = y >= 0
        return float(-np.log(np.maximum(P[np.arange(len(y))[ok], y[ok]], 1e-9)).mean())

    def tune_smoothing(self, q: pd.DataFrame, grid=(3.0, 10.0, 30.0), target: str = 'reason') -> float:
        best = min(grid, key=lambda m: self.log_loss(q, target, smoothing=m))
        self.smoothing = float(best)
        return self.smoothing

    # ------------------------------------------------------------------ queries with evidence
    def evidence(self, carrier, diagnosis=None, provider=None) -> dict:
        enc = self._encode(self._query(carrier, diagnosis, provider))
        return {name: float(self._C['reason'][name][enc[name]].sum()) for name in LEVELS}

    @staticmethod
    def _query(carrier, diagnosis, provider):
        return pd.DataFrame({'carrier_name': [str(carrier)],
                             'diagnosis_code': [str(diagnosis) if diagnosis else MISSING],
                             'provider_id': [str(provider) if provider else MISSING]})

    def suggest(self, carrier, diagnosis=None, provider=None, target: str = 'reason', top: int = 10,
                reason: str | None = None, action_mode: str = 'direct') -> Suggestion:
        """Ranked reasons or actions for one denied claim, with the claim counts that support them."""
        self._check()
        q = self._query(carrier, diagnosis, provider)
        mode = action_mode
        if target == 'action' and reason is not None:
            q['denial_reason'], mode = str(reason), 'known_reason'
        P = self.predict_proba(q, target, action_mode=mode)[0]
        enc = self._encode(q)
        classes = self.reasons_ if target == 'reason' else self.actions_
        order = np.argsort(-P)[:top]
        at_carrier = self._C[target]['carrier'][enc['carrier']].toarray()[0]
        at_ctx = self._C[target]['carrier_dx_prov'][enc['carrier_dx_prov']].toarray()[0]
        rows = []
        for rank, j in enumerate(order, 1):
            code = str(classes[j])
            rows.append({'rank': rank, 'code': code, 'probability': float(P[j]),
                         'claims_at_carrier': float(at_carrier[j]), 'claims_in_full_context': float(at_ctx[j]),
                         'description': self.descriptions.get(code, '') if target == 'reason' else ''})
        ev = self.evidence(carrier, diagnosis, provider)
        low = ev['carrier'] < self.min_support
        note = ''
        if ev['carrier'] == 0:
            note = 'Carrier not seen in the local graph: the ranking comes from the prior' + \
                   (' and shared or similar-carrier evidence.' if (self.shared_ or self._nb) else '.')
        elif low:
            note = f"Only {ev['carrier']:.0f} observations for this carrier: treat the ranking as weak evidence."
        return Suggestion(pd.DataFrame(rows), ev, low, note)

    def reason_action_table(self, reason: str, top: int = 5) -> pd.DataFrame:
        self._check()
        i = self.reasons_.get_indexer([str(reason)])[0]
        if i < 0:
            return pd.DataFrame(columns=['action', 'claims', 'share'])
        row = self._r2a[i].toarray()[0]
        order = np.argsort(-row)[:top]
        return pd.DataFrame({'action': [str(self.actions_[j]) for j in order], 'claims': row[order],
                             'share': row[order] / max(row.sum(), 1e-12)})

    # ------------------------------------------------------------------ export, persistence, subgraph
    def stats(self) -> dict:
        self._check()
        return {'claims': self.n_claims_, 'carriers': len(self._index['carrier']), 'reasons': len(self.reasons_),
                'actions': len(self.actions_), 'groups': len(self.groups_),
                'carrier_dx_nodes': len(self._index['carrier_dx']), 'carrier_prov_nodes': len(self._index['carrier_prov']),
                'carrier_dx_prov_nodes': len(self._index['carrier_dx_prov']),
                'reason_edges': int(sum(C.nnz for C in self._C['reason'].values()) + self._r2a.nnz),
                'action_edges': int(sum(C.nnz for C in self._C['action'].values())),
                'similar_edges': 0 if self._nb is None else int(self._nb['W'].nnz),
                'shared_sources': 0 if self.shared_ is None else self.shared_.n_sources}

    def export_edges(self, directory) -> list[Path]:
        """Write nodes and edges as Parquet tables that other graph tools can load."""
        self._check()
        out = Path(directory)
        out.mkdir(parents=True, exist_ok=True)
        files = []
        for target, classes in (('reason', self.reasons_), ('action', self.actions_)):
            for name, cols in LEVELS.items():
                coo = self._C[target][name].tocoo()
                keep = coo.row < len(self._index[name])
                keys = (self._index[name].to_frame(index=False) if len(cols) > 1
                        else pd.DataFrame({cols[0]: self._index[name].to_numpy()}))
                edges = keys.iloc[coo.row[keep]].reset_index(drop=True)
                edges['class'] = classes[coo.col[keep]].to_numpy()
                edges['weight'] = coo.data[keep]
                f = out / f'edges_{name}_{target}.parquet'
                edges.to_parquet(f, index=False)
                files.append(f)
        r2a = self._r2a.tocoo()
        pd.DataFrame({'reason': self.reasons_[r2a.row].to_numpy(), 'action': self.actions_[r2a.col].to_numpy(),
                      'weight': r2a.data}).to_parquet(out / 'edges_reason_action.parquet', index=False)
        files.append(out / 'edges_reason_action.parquet')
        if self._nb is not None:
            W = self._nb['W'].tocoo()
            car = self._index['carrier']
            pd.DataFrame({'carrier': car[W.row].to_numpy(), 'similar_carrier': car[W.col].to_numpy(), 'weight': W.data}
                         ).to_parquet(out / 'edges_carrier_similar.parquet', index=False)
            files.append(out / 'edges_carrier_similar.parquet')
        nodes = pd.DataFrame({'reason': self.reasons_, 'group': [self.groups_[g] for g in self._group_of],
                              'claims': np.asarray(self._r2a.sum(1)).ravel()})
        nodes['description'] = nodes.reason.map(self.descriptions).fillna('')
        nodes.to_parquet(out / 'nodes_reason.parquet', index=False)
        self.carriers_.reset_index().to_parquet(out / 'nodes_carrier.parquet', index=False)
        return files + [out / 'nodes_reason.parquet', out / 'nodes_carrier.parquet']

    def save(self, path) -> Path:
        self._check()
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, p)
        return p

    @staticmethod
    def load(path) -> 'DenialGraph':
        return joblib.load(path)

    def to_networkx(self, carrier, diagnosis=None, provider=None, top_reasons: int = 6, top_actions: int = 3,
                    top_similar: int = 3):
        """Subgraph around one query: context nodes, similar carriers, the top reasons, their groups and follow-up actions."""
        import networkx as nx
        self._check()
        s = self.suggest(carrier, diagnosis, provider, 'reason', top_reasons)
        enc = self._encode(self._query(carrier, diagnosis, provider))
        g = nx.DiGraph()
        c_node = f'Carrier: {carrier}'
        g.add_node(c_node, kind='carrier')
        ctx = [(c_node, 'carrier')]
        if diagnosis:
            ctx.append((f'Carrier+Dx: {diagnosis}', 'carrier_dx'))
            g.add_node(ctx[-1][0], kind='context')
            g.add_edge(c_node, ctx[-1][0], label='REFINED_BY', weight=self.evidence(carrier, diagnosis)['carrier_dx'])
        if provider:
            ctx.append((f'Carrier+Provider: {provider}', 'carrier_prov'))
            g.add_node(ctx[-1][0], kind='context')
            g.add_edge(c_node, ctx[-1][0], label='REFINED_BY', weight=self.evidence(carrier, None, provider)['carrier_prov'])
        for _, nb in self.similar_to(carrier, top_similar).iterrows():
            g.add_node(f"Similar: {nb['carrier']}", kind='similar')
            g.add_edge(c_node, f"Similar: {nb['carrier']}", label='SIMILAR_TO', weight=float(nb['similarity']))
        for _, row in s.table.iterrows():
            r_node = f"Reason: {row['code']}"
            g.add_node(r_node, kind='reason', probability=row['probability'])
            j = self.reasons_.get_indexer([row['code']])[0]
            for node, level in ctx:
                n = float(self._C['reason'][level][enc[level]][0, j])
                if n > 0:
                    g.add_edge(node, r_node, label='DENIED_WITH', weight=n)
            grp = f"Group: {self.groups_[self._group_of[j]]}"
            g.add_node(grp, kind='group')
            g.add_edge(r_node, grp, label='IN_GROUP', weight=1.0)
            for _, a in self.reason_action_table(row['code'], top_actions).iterrows():
                a_node = f"Action: {a['action']}"
                g.add_node(a_node, kind='action')
                g.add_edge(r_node, a_node, label='LED_TO', weight=float(a['claims']))
        return g

    def _check(self):
        if not self._fitted:
            raise RuntimeError('call fit() first')
