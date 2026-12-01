"""Carrier-first knowledge graph for denied claims (no clustering, no grouping into OTHER).
Graph: Carrier -> (Carrier+Diagnosis | Carrier+Provider | Carrier+Diagnosis+Provider) context nodes -> Reason / Action nodes.
Every edge stores a (time-decayed) count of denied claims from the TRAIN window. Prediction drills down from the carrier:
  P0 = hospital prior;  P1 = carrier evidence smoothed toward P0;  P2 = context evidence smoothed toward P1 (Dirichlet back-off).
Scope: claims flagged DENIED only, five state hospitals from the real extract, chronological 70/10/20 split.
Reason space = ALL distinct reason codes; action space = ALL categories. Collapsed views are derived only for comparison with the
earlier classifier results. Usage: python carrier_knowledge_graph.py            Output: experiments/results_kg.json"""
import json, time, sqlite3
from pathlib import Path
import numpy as np, pandas as pd
from scipy import sparse
from sklearn.metrics import f1_score
ROOT = Path(__file__).resolve().parent
DB = ROOT.parent / 'src' / 'data' / 'claims_database.db'
NSTATES, TOP_REASONS, MIN_CAT = 5, 20, 1000
MS = [3.0, 10.0, 30.0]
CONFIGS = [('carrier', 'local', None), ('carrier_dx', 'local', None), ('carrier_prov', 'local', None), ('carrier_dx_prov', 'local', None),
           ('carrier_poe', 'local', None), ('carrier_poe', 'pooled', None), ('carrier_poe', 'pooled', 180.0)]
BUCKETS = [('unseen', 0, 0), ('1-9', 1, 9), ('10-99', 10, 99), ('100-999', 100, 999), ('1000+', 1000, 10 ** 9)]


def load():
    c = sqlite3.connect(DB)
    d = pd.read_sql("select carrier_name,provider_id,diagnosis_code,subscriber_state,service_date,denial_reason,denial_category "
                    "from claims where client_id='default' and denial_status='DENIED'", c)
    d['service_date'] = pd.to_datetime(d.service_date)
    states = d.subscriber_state.value_counts().index[:NSTATES].tolist()
    d = d[d.subscriber_state.isin(states)].sort_values('service_date', kind='stable').reset_index(drop=True)
    d['day'] = (d.service_date - d.service_date.min()).dt.days.astype(float)
    return d, states


def split(n):
    a, b = int(.7 * n), int(.8 * n)
    return slice(0, a), slice(a, b), slice(b, n)


class Graph:
    """Count matrices (context node x class) for one target, built from a set of training rows with optional time decay."""
    def __init__(self, keys, y, K, rows, day, tref, tau):
        w = np.ones(len(rows), 'float32') if tau is None else np.exp(-(tref - day[rows]) / tau).astype('float32')
        self.K = K
        self.C = {n: sparse.csr_matrix((w, (k[rows], y[rows])), shape=(k.max() + 1, K)) for n, k in keys.items()}
        tot = np.bincount(y[rows], weights=w, minlength=K)
        self.P0 = ((tot + 0.01) / (tot.sum() + 0.01 * K)).astype('float32')

    def level(self, name, keys, rows, Pprev, m):
        N = self.C[name][keys[name][rows]].toarray()
        return (N + m * Pprev) / (N.sum(1, keepdims=True) + m)

    def predict(self, variant, keys, rows, m):
        P0 = np.tile(self.P0, (len(rows), 1))
        P1 = self.level('c', keys, rows, P0, m)
        if variant == 'carrier':
            return P1
        if variant == 'carrier_dx':
            return self.level('cd', keys, rows, P1, m)
        if variant == 'carrier_prov':
            return self.level('cp', keys, rows, P1, m)
        if variant == 'carrier_dx_prov':
            return self.level('cdp', keys, rows, self.level('cd', keys, rows, P1, m), m)
        Pd, Pp = self.level('cd', keys, rows, P1, m), self.level('cp', keys, rows, P1, m)   # product of experts
        P = Pd * Pp / np.maximum(P1, 1e-9)
        return P / P.sum(1, keepdims=True)


def ranks(P, y):
    pt = P[np.arange(len(y)), y]
    return (P >= pt[:, None]).sum(1)          # pessimistic: ties count as ahead


def metrics(P, y, support, keep, K):
    r = ranks(P, y)
    out = {f'hit@{k}': float((r <= k).mean()) for k in (1, 3, 5, 10)}
    out['mrr'] = float((1.0 / r).mean())
    out['by_support'] = {}
    sup = support[y]
    for name, lo, hi in BUCKETS:
        mk = (sup >= lo) & (sup <= hi)
        out['by_support'][name] = {'share': float(mk.mean()), 'hit@3': float((r[mk] <= 3).mean()) if mk.any() else None}
    # collapsed view (top classes + OTHER) only for comparison with the earlier classifiers
    kc = len(keep) + 1
    lut = np.full(K, len(keep)); lut[keep] = np.arange(len(keep))
    P2 = np.hstack([P[:, keep], np.maximum(1 - P[:, keep].sum(1, keepdims=True), 0)])
    y2 = lut[y]; pred = P2.argmax(1)
    out['collapsed'] = {'acc': float((pred == y2).mean()), 'top3': float((np.argsort(-P2, 1)[:, :3] == y2[:, None]).any(1).mean()),
                        'macro_f1': float(f1_score(y2, pred, average='macro', labels=list(range(kc)), zero_division=0))}
    return out


def main():
    t0 = time.time()
    log = lambda *a: print(f'[{time.time() - t0:5.0f}s]', *a, flush=True)
    d, states = load()
    sp, idx = {}, {s: np.where(d.subscriber_state.values == s)[0] for s in states}
    for s in states:
        sp[s] = dict(zip(('tr', 'va', 'te'), [idx[s][sl] for sl in split(len(idx[s]))]))
    trall = np.concatenate([sp[s]['tr'] for s in states])
    yr, rcls = pd.factorize(d.denial_reason)
    ya, acls = pd.factorize(d.denial_category)
    keys = {'c': pd.factorize(d.carrier_name)[0],
            'cd': d.groupby(['carrier_name', 'diagnosis_code']).ngroup().values,
            'cp': d.groupby(['carrier_name', 'provider_id']).ngroup().values,
            'cdp': d.groupby(['carrier_name', 'diagnosis_code', 'provider_id']).ngroup().values}
    tasks = {'reason': (yr, len(rcls), np.argsort(-np.bincount(yr[trall]))[:TOP_REASONS]),
             'action': (ya, len(acls), np.where(np.bincount(ya[trall], minlength=len(acls)) >= MIN_CAT)[0])}
    log('hospitals', {s: len(idx[s]) for s in states}, '| distinct reasons', len(rcls), '| actions', len(acls),
        '| carriers', int(keys['c'].max() + 1))
    res = {'states': states, 'n_reason_classes': len(rcls), 'n_action_classes': len(acls), 'runs': [], 'examples': []}
    for s in states:
        tr, va, te_ = sp[s]['tr'], sp[s]['va'], sp[s]['te']
        tref = d.day.values[te_[0]]
        pool = np.concatenate([tr] + [sp[h]['tr'][d.day.values[sp[h]['tr']] < tref] for h in states if h != s])
        for task, (y, K, keep) in tasks.items():
            support = np.bincount(y[tr], minlength=K)
            P0 = np.tile(((support + 0.01) / (support.sum() + 0.01 * K)).astype('float32'), (len(te_), 1))
            res['runs'].append(dict(hospital=s, task=task, model='majority', m=None, **metrics(P0, y[te_], support, keep, K)))
            graphs = {}
            for variant, scope, tau in CONFIGS:
                rows = tr if scope == 'local' else pool
                gk = (scope, tau)
                if gk not in graphs:
                    graphs[gk] = Graph(keys, y, K, rows, d.day.values, tref, tau)
                G = graphs[gk]
                best = None
                for m in MS:                                  # tune smoothing strength on the validation window
                    Pv = G.predict(variant, keys, va, m)
                    ll = -np.log(np.maximum(Pv[np.arange(len(va)), y[va]], 1e-9)).mean()
                    if best is None or ll < best[0]:
                        best = (ll, m)
                m = best[1]
                Pt = G.predict(variant, keys, te_, m)
                name = variant + ('' if scope == 'local' else '+pooled') + ('' if tau is None else f'+decay{int(tau)}')
                r = metrics(Pt, y[te_], support, keep, K)
                res['runs'].append(dict(hospital=s, task=task, model=name, m=m, val_logloss=float(best[0]), **r))
                log(s, task, '%-34s m=%-4g hit@1 %.3f hit@3 %.3f hit@10 %.3f mrr %.3f | collapsed acc %.3f top3 %.3f F1 %.3f' % (
                    name, m, r['hit@1'], r['hit@3'], r['hit@10'], r['mrr'], r['collapsed']['acc'], r['collapsed']['top3'], r['collapsed']['macro_f1']))
            # lookup-style baseline: carrier counts only, almost no smoothing
            G = graphs[('local', None)]
            Pt = G.predict('carrier', keys, te_, 0.01)
            res['runs'].append(dict(hospital=s, task=task, model='carrier_counts_only', m=0.01, **metrics(Pt, y[te_], support, keep, K)))
            if s == states[0] and task == 'reason':          # evidence-trail examples for the thesis
                G = graphs[('pooled', None)]
                rng = np.random.RandomState(0)
                for i in rng.choice(len(te_), 6, replace=False):
                    row = te_[i:i + 1]
                    Pr = G.predict('carrier_poe', keys, row, 10.0)[0]
                    top = np.argsort(-Pr)[:3]
                    ev = {n: float(G.C[n][keys[n][row]].sum()) for n in ('c', 'cd', 'cp')}
                    res['examples'].append({'carrier': d.carrier_name.iloc[row[0]], 'diagnosis': d.diagnosis_code.iloc[row[0]],
                                            'provider': d.provider_id.iloc[row[0]], 'true_reason': d.denial_reason.iloc[row[0]],
                                            'evidence_claims': ev, 'top3': [(str(rcls[j]), round(float(Pr[j]), 3)) for j in top]})
        json.dump(res, open(ROOT / 'results_kg.json', 'w'))
    log('FINISHED')


if __name__ == '__main__':
    main()
