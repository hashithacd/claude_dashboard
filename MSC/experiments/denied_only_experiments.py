"""Denied-only, CLUSTER-FIRST carrier-based denial reason / action experiments on hospitals derived from the real extract.
Scope: claims already flagged DENIED. Paid claims (denial_status == 'PAID') are excluded from training and evaluation
(at inference they are flagged paid by rule and never reach the model).
Hospitals: the N largest states of the real 'default' client, each treated as one hospital (shared carriers across states).
Task 1: denial_reason (top-K CARC codes + OTHER).  Task 2: denial_category (action), with
  claim features only | + true reason (oracle upper bound) | + predicted reason (cascade).
Features: pre-adjudication only (carrier, provider, diagnosis, time); carrier/diagnosis priors are out-of-fold on TRAIN.
Carrier approach: K-means over TRAIN denied-only carrier profiles -> cluster-specific LightGBM, blended with the global model.
Split: chronological 70/10/20 per hospital.   Usage: python denied_only_experiments.py [--states 5] [seeds...]"""
import sys, json, time, math, warnings, re, sqlite3
from pathlib import Path
import numpy as np, pandas as pd, lightgbm as lgb
from sklearn.cluster import KMeans
from sklearn.metrics import f1_score, silhouette_score
warnings.filterwarnings('ignore')
ROOT = Path(__file__).resolve().parent
DB = ROOT.parent / 'src' / 'data' / 'claims_database.db'
args = sys.argv[1:]
NSTATES = 5
if '--states' in args:
    i = args.index('--states'); NSTATES = int(args[i + 1]); del args[i:i + 2]
SEEDS = [int(s) for s in args] or [1, 2, 3]
TOP_REASONS, TOP_DX, MIN_CAT, TE_M, MIN_CARRIER, MIN_CLUSTER_ROWS, ALPHA = 20, 30, 1000, 20.0, 30, 3000, 0.5


def load():
    c = sqlite3.connect(DB)
    d = pd.read_sql("select carrier_name,provider_id,diagnosis_code,subscriber_state,service_date,denial_reason,denial_category "
                    "from claims where client_id='default' and denial_status='DENIED'", c)
    d['service_date'] = pd.to_datetime(d.service_date)
    states = d.subscriber_state.value_counts().index[:NSTATES]
    d = d[d.subscriber_state.isin(states)].sort_values('service_date', kind='stable').reset_index(drop=True)
    d['month'] = d.service_date.dt.month; d['dow'] = d.service_date.dt.dayofweek
    d['t'] = (d.service_date - d.service_date.min()).dt.days / 365.0
    return d, list(states)


def split(n):
    a, b = int(.7 * n), int(.8 * n)
    return slice(0, a), slice(a, b), slice(b, n)


def te(codes_all, y, K, tr_idx, apply_idx, folds, seed):
    """Smoothed class prior per key; TRAIN rows get out-of-fold values, others use all of TRAIN."""
    nk = codes_all.max() + 1
    prior = np.bincount(y[tr_idx], minlength=K) / len(tr_idx)

    def table(idx):
        c = np.zeros((nk, K)); np.add.at(c, (codes_all[idx], y[idx]), 1); return c

    def enc(c, rows):
        cc = c[codes_all[rows]]; return ((cc + TE_M * prior) / (cc.sum(1, keepdims=True) + TE_M)).astype('float32')
    full = table(tr_idx)
    out_tr = np.zeros((len(tr_idx), K), 'float32')
    f = np.random.RandomState(seed).randint(0, folds, len(tr_idx))
    for k in range(folds):
        out_tr[f == k] = enc(full - table(tr_idx[f == k]), tr_idx[f == k])
    return out_tr, enc(full, apply_idx)


def build(df, ycols, tr_idx, app_idx, seed, extra_tr=None, extra_app=None):
    """df: pooled frame; tr_idx/app_idx index arrays into df. ycols: {name: (y, K)} targets to target-encode."""
    ca = pd.factorize(df.carrier_name)[0]
    da = pd.factorize(df.diagnosis_code)[0]
    cn = np.bincount(ca[tr_idx], minlength=ca.max() + 1); dn = np.bincount(da[tr_idx], minlength=da.max() + 1)
    num = np.column_stack([df.month, df.dow, df.t, np.log1p(cn[ca]), np.log1p(dn[da])]).astype('float32')
    prov = pd.get_dummies(df.provider_id).values.astype('float32')
    top = df.diagnosis_code.iloc[tr_idx].value_counts().index[:TOP_DX]
    dxh = np.column_stack([(df.diagnosis_code == x).values for x in top]).astype('float32')
    base = np.hstack([num, prov, dxh])
    Xtr, Xap = [base[tr_idx]], [base[app_idx]]
    for name, (y, K) in ycols.items():
        for codes in (ca, da):
            a, b = te(codes, y, K, tr_idx, app_idx, 5, seed); Xtr.append(a); Xap.append(b)
    if extra_tr is not None:
        Xtr.append(extra_tr); Xap.append(extra_app)
    return np.hstack(Xtr), np.hstack(Xap)


def fit_lgb(X, y, Xv, yv, K, seed, fast=False):
    w = (np.bincount(y, minlength=K) + 1.0) ** -0.5; sw = w[y] / w[y].mean()
    m = lgb.LGBMClassifier(objective='multiclass', n_estimators=150 if fast else 300, learning_rate=0.1 if fast else 0.06, num_leaves=31,
                           colsample_bytree=0.5, subsample=0.8, subsample_freq=1, min_child_samples=30, random_state=seed, n_jobs=8, verbose=-1)
    if len(yv) and not fast:
        keep = np.isin(yv, np.unique(y)); Xv, yv = Xv[keep], yv[keep]
    if len(yv) >= 200 and not fast:
        m.fit(X, y, sample_weight=sw, eval_set=[(Xv, yv)], callbacks=[lgb.early_stopping(25, verbose=False)])
    else:
        m.set_params(n_estimators=80 if len(y) < 3000 else m.n_estimators); m.fit(X, y, sample_weight=sw)
    return m


def proba(m, X, K):
    Q = np.zeros((len(X), K)); Q[:, m.classes_] = m.predict_proba(X); return Q


def tune_scale(P, y, K, passes=2):
    grid = np.exp(np.linspace(np.log(0.25), np.log(8), 11)); w = np.ones(K)
    f = lambda w_: f1_score(y, (P * w_).argmax(1), average='macro', labels=list(range(K)), zero_division=0)
    best = f(w)
    for _ in range(passes):
        for k in range(K):
            for g in grid:
                w2 = w.copy(); w2[k] = g; s = f(w2)
                if s > best + 1e-6: best, w = s, w2
    return w


def metrics(y, P, K, ymaj):
    pred = P.argmax(1); top3 = np.argsort(-P, 1)[:, :3]
    return {'acc': float((pred == y).mean()), 'top3': float((top3 == y[:, None]).any(1).mean()),
            'macro_f1': float(f1_score(y, pred, average='macro', labels=list(range(K)), zero_division=0)),
            'weighted_f1': float(f1_score(y, pred, average='weighted', zero_division=0)),
            'majority_acc': float((y == ymaj).mean()),
            'per_class_f1': [float(x) for x in f1_score(y, pred, average=None, labels=list(range(K)), zero_division=0)]}


def cluster_map(df, tr_idx, yr, yc, Kr, Kc, seed):
    t = df.iloc[tr_idx]; carr = t.carrier_name.values
    g = pd.Series(carr).value_counts(); names = g.index[g >= MIN_CARRIER].to_numpy()
    if len(names) < 10: return {}, 0, 0.0
    grp = t.denial_reason.str.extract(r'^([A-Za-z]+)')[0].fillna('x').values
    parts = [np.log1p(g[names].values)[:, None]]
    for arr, kk in ((grp, None), (yc[tr_idx], Kc)):
        ct = pd.crosstab(pd.Series(carr, name='c'), pd.Series(arr, name='v'), normalize='index').reindex(names).fillna(0)
        parts.append(ct.values)
    parts.append((t.groupby('carrier_name').diagnosis_code.nunique().reindex(names).values / g[names].values)[:, None])
    F = np.hstack(parts); F = (F - F.mean(0)) / (F.std(0) + 1e-9)
    best = (-1, None, None)
    for k in range(2, 7):
        km = KMeans(k, n_init=5, random_state=seed).fit(F); s = silhouette_score(F, km.labels_)
        if s > best[0]: best = (s, k, km.labels_)
    return dict(zip(names, best[2])), best[1], float(best[0])


def cluster_fit(X_tr, y_tr, X_ap, nva, y_va, cl_tr, cl_ap, K, k, seed, Pg):
    """Cluster-first prediction: one model per carrier cluster; rows of small or unclustered carriers fall back to Pg."""
    P = Pg.copy()
    for j in range(k):
        mt = cl_tr == j
        if mt.sum() < MIN_CLUSTER_ROWS:
            continue
        ma = cl_ap == j
        mv = cl_ap[:nva] == j
        m = fit_lgb(X_tr[mt], y_tr[mt], X_ap[:nva][mv], y_va[mv], K, seed)
        if ma.any():
            P[ma] = proba(m, X_ap[ma], K)
    return P


def oof_probs(X_tr, y_tr, cl_tr, K, k, seed, by_cluster):
    """3-fold out-of-fold class probabilities on TRAIN (global fast model, or cluster-first fast models)."""
    fold = np.random.RandomState(seed).randint(0, 3, len(y_tr))
    out = np.zeros((len(y_tr), K), 'float32')
    for f in range(3):
        a, b = fold != f, fold == f
        g = fit_lgb(X_tr[a], y_tr[a], None, y_tr[b][:0], K, seed, fast=True)
        out[b] = proba(g, X_tr[b], K)
        if by_cluster:
            for j in range(k):
                ma, mb = a & (cl_tr == j), b & (cl_tr == j)
                if ma.sum() >= MIN_CLUSTER_ROWS and mb.any():
                    m = fit_lgb(X_tr[ma], y_tr[ma], None, y_tr[ma][:0], K, seed, fast=True)
                    out[mb] = proba(m, X_tr[mb], K)
    return out


def profile(d, tr, cl_all, k, yr, yc, rc, cats):
    rows = []
    for j in range(k):
        m = tr[cl_all[tr] == j]
        if len(m) == 0:
            continue
        rr = pd.Series(yr[m]).value_counts(normalize=True).head(3)
        aa = pd.Series(yc[m]).value_counts(normalize=True).head(3)
        rows.append({'cluster': j, 'carriers': int(d.carrier_name.iloc[m].nunique()), 'train_rows': int(len(m)),
                     'top_reasons': {(rc + ['OTHER'])[i]: round(float(v), 3) for i, v in rr.items()},
                     'top_actions': {(cats + ['OTHER'])[i]: round(float(v), 3) for i, v in aa.items()}})
    return rows


def main():
    t0 = time.time()
    log = lambda *a: print(f'[{time.time() - t0:6.0f}s]', *a, flush=True)
    d, states = load()
    n_h = {s: int((d.subscriber_state == s).sum()) for s in states}
    log('hospitals(denied claims):', n_h)
    idx = {s: np.where(d.subscriber_state.values == s)[0] for s in states}
    sp = {s: dict(zip(('tr', 'va', 'te'), [idx[s][sl] for sl in split(len(idx[s]))])) for s in states}
    trall = np.concatenate([sp[s]['tr'] for s in states])
    rc = d.denial_reason.iloc[trall].value_counts().index[:TOP_REASONS].tolist()
    rmap = {r: i for i, r in enumerate(rc)}
    yr = d.denial_reason.map(lambda x: rmap.get(x, TOP_REASONS)).values
    Kr = TOP_REASONS + 1
    cc = d.denial_category.iloc[trall].value_counts()
    cats = cc.index[cc >= MIN_CAT].tolist()
    cmap_ = {c: i for i, c in enumerate(cats)}
    yc = d.denial_category.map(lambda x: cmap_.get(x, len(cats))).values
    Kc = len(cats) + 1
    res = {'states': states, 'hospital_denied_claims': n_h, 'reason_classes': rc + ['OTHER'], 'category_classes': cats + ['OTHER'],
           'seeds': SEEDS, 'runs': [], 'clusters': []}
    out = ROOT / ('results_denied_only.json' if SEEDS == [1, 2, 3] else 'results_denied_only_seed' + '_'.join(map(str, SEEDS)) + '.json')
    for seed in SEEDS:
        for s in states:
            tr, va, te_ = sp[s]['tr'], sp[s]['va'], sp[s]['te']
            app = np.concatenate([va, te_])
            nva = len(va)
            # ---- STEP 1: carrier clustering (TRAIN window only, denied-only carrier profiles) ----
            cm, k, sil = cluster_map(d, tr, yr, yc, Kr, Kc, seed)
            cl_all = d.carrier_name.map(cm).fillna(-1).astype(int).values
            ctr, cap = cl_all[tr], cl_all[app]
            res['clusters'].append({'seed': seed, 'hospital': s, 'k': int(k), 'silhouette': sil, 'carriers_clustered': len(cm),
                                    'share_train_rows_clustered': float((ctr >= 0).mean()),
                                    'profiles': profile(d, tr, cl_all, k, yr, yc, rc, cats)})
            log(seed, s, 'clusters k=%d silhouette=%.2f carriers=%d rows_clustered=%.2f' % (k, sil, len(cm), (ctr >= 0).mean()))

            def rec(task, model, y, K, ymaj, P, tuned=False):
                Pt = P[nva:] * tune_scale(P[:nva], y[va], K) if tuned else P[nva:]
                r = metrics(y[te_], Pt, K, ymaj)
                nm = model + ('_tuned' if tuned else '')
                res['runs'].append(dict(seed=seed, hospital=s, task=task, model=nm, **r))
                log(seed, s, task, nm, 'acc %.3f top3 %.3f macroF1 %.3f' % (r['acc'], r['top3'], r['macro_f1']))

            for task, y, K in (('reason', yr, Kr), ('action', yc, Kc)):   # baselines: majority and per-carrier lookup
                ymaj = np.bincount(y[tr], minlength=K).argmax()
                mj = pd.DataFrame({'c': d.carrier_name.values[tr], 'y': y[tr]}).groupby('c').y.agg(lambda z: z.mode()[0])
                pl = d.carrier_name.iloc[te_].map(mj).fillna(ymaj).astype(int).values
                res['runs'].append(dict(seed=seed, hospital=s, task=task, model='carrier_lookup', **metrics(y[te_], np.eye(K)[pl], K, ymaj)))
                res['runs'].append(dict(seed=seed, hospital=s, task=task, model='majority',
                                        **metrics(y[te_], np.tile(np.eye(K)[ymaj], (len(te_), 1)), K, ymaj)))
            # ---- STEP 2a: carrier-based DENIAL REASON prediction ----
            Xtr, Xap = build(d, {'r': (yr, Kr)}, tr, app, seed)
            ymaj = np.bincount(yr[tr], minlength=Kr).argmax()
            Pg = proba(fit_lgb(Xtr, yr[tr], Xap[:nva], yr[va], Kr, seed), Xap, Kr)
            Pc = cluster_fit(Xtr, yr[tr], Xap, nva, yr[va], ctr, cap, Kr, k, seed, Pg)
            for name, P in (('global', Pg), ('cluster_first', Pc), ('cluster_first_blend', ALPHA * Pc + (1 - ALPHA) * Pg)):
                rec('reason', name, yr, Kr, ymaj, P)
                if name != 'cluster_first_blend':
                    rec('reason', name, yr, Kr, ymaj, P, tuned=True)
            # ---- STEP 2b: carrier-based ACTION prediction ----
            ymaj = np.bincount(yc[tr], minlength=Kc).argmax()
            Xa_tr, Xa_ap = build(d, {'c': (yc, Kc)}, tr, app, seed)
            oh = np.eye(Kr, dtype='float32')
            Poof_g = oof_probs(Xtr, yr[tr], ctr, Kr, k, seed, False)    # predicted reason, global
            Poof_c = oof_probs(Xtr, yr[tr], ctr, Kr, k, seed, True)     # predicted reason, cluster-first
            oracle = (np.hstack([Xa_tr, oh[yr[tr]]]), np.hstack([Xa_ap, oh[yr[app]]]))
            feats = {'claim_only': (Xa_tr, Xa_ap, Xa_tr, Xa_ap),
                     'cascade_pred_reason': (np.hstack([Xa_tr, Poof_g]), np.hstack([Xa_ap, Pg.astype('float32')]),
                                             np.hstack([Xa_tr, Poof_c]), np.hstack([Xa_ap, Pc.astype('float32')])),
                     'oracle_true_reason': oracle + oracle}
            for fname, (Ag, Bg, Ac, Bc) in feats.items():
                Pg2 = proba(fit_lgb(Ag, yc[tr], Bg[:nva], yc[va], Kc, seed), Bg, Kc)
                Pc2 = cluster_fit(Ac, yc[tr], Bc, nva, yc[va], ctr, cap, Kc, k, seed, Pg2)
                for name, P in (('global_' + fname, Pg2), ('cluster_first_' + fname, Pc2)):
                    rec('action', name, yc, Kc, ymaj, P)
                    rec('action', name, yc, Kc, ymaj, P, tuned=True)
            json.dump(res, open(out, 'w'))
    log('FINISHED')


if __name__ == '__main__':
    main()
