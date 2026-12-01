"""Carrier/payer-segmented denial-category experiment (chronological split, train-only clustering statistics).
Pipeline: cluster payers (K-means on TRAIN-period carrier statistics) -> one LightGBM per cluster -> blend with a global model.
Compares: global | global+cluster_id | cluster-specific | ensemble (cluster/global blend), each raw and with
class-wise probability scaling tuned on the validation window to maximise macro-F1.
Usage: python carrier_cluster_experiments.py [--key payer_id|carrier_name] [seeds...]
Output: experiments/results_carrier.json"""
import sys, json, time, warnings
import numpy as np, pandas as pd
import lightgbm as lgb
from sklearn.cluster import KMeans
from sklearn.metrics import f1_score, silhouette_score
warnings.filterwarnings('ignore')

args = sys.argv[1:]
KEY = 'payer_id'
if '--key' in args:
    i = args.index('--key')
    KEY = args[i + 1]
    del args[i:i + 2]
SEEDS = [int(s) for s in args] or [1, 2, 3]
sys.argv = sys.argv[:1]  # the imported module parses argv itself
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
import leakfree_experiments as L
MIN_CARRIER_CLAIMS = 30     # carriers below this (or unseen in train) use the global model
MIN_CLUSTER_ROWS = 3000
MIN_CLUSTER_DENIED = 150
ALPHA = 0.5                 # ensemble blend weight on the cluster model


def carrier_stats(d, tr, classes):
    t = d.iloc[tr]
    g = t.groupby(KEY)
    s = pd.DataFrame({'n': g.size(), 'amt': g.claim_amount.mean(), 'days': g.days_to_process.mean(),
                      'proc': g.procedure_code.nunique(), 'dx': g.diagnosis_code.nunique()})
    s = s[s.n >= MIN_CARRIER_CLAIMS]
    shares = pd.crosstab(t[KEY], t.denial_category, normalize='index').reindex(columns=classes, fill_value=0).loc[s.index]
    F = np.column_stack([np.log1p(s.n), np.log1p(s.amt), s.days.fillna(s.days.mean()), np.log1p(s.proc), np.log1p(s.dx), shares.values])
    F = (F - F.mean(0)) / (F.std(0) + 1e-9)
    return s.index.to_numpy(), F


def cluster_carriers(names, F, seed):
    best = (-1, None, None)
    for k in range(2, min(7, len(names) - 1)):
        km = KMeans(k, n_init=10, random_state=seed).fit(F)
        sc = silhouette_score(F, km.labels_)
        if sc > best[0]:
            best = (sc, k, km.labels_)
    return dict(zip(names, best[2])), best[1], best[0]


def fit_lgb(X, y, Xv, yv, K, seed):
    w = (np.bincount(y, minlength=K) + 1.0) ** -0.5
    sw = w[y] / w[y].mean()
    m = lgb.LGBMClassifier(objective='multiclass', n_estimators=250, learning_rate=0.08, num_leaves=31, colsample_bytree=0.5,
                           subsample=0.8, subsample_freq=1, min_child_samples=30, random_state=seed, n_jobs=8, verbose=-1)
    if len(yv) >= 200:
        m.fit(X, y, sample_weight=sw, eval_set=[(Xv, yv)], callbacks=[lgb.early_stopping(25, verbose=False)])
    else:
        m.set_params(n_estimators=120)
        m.fit(X, y, sample_weight=sw)
    return m


def proba(m, X, K):
    Q = np.zeros((len(X), K))
    Q[:, m.classes_] = m.predict_proba(X)
    return Q


def tune_scale(P, y, K, passes=2):
    grid = np.exp(np.linspace(np.log(0.2), np.log(12), 13))
    w = np.ones(K)
    f = lambda w_: f1_score(y, (P * w_).argmax(1), average='macro', labels=list(range(K)), zero_division=0)
    best = f(w)
    for _ in range(passes):
        for k in range(K):
            for gk in grid:
                w2 = w.copy()
                w2[k] = gk
                s = f(w2)
                if s > best + 1e-6:
                    best, w = s, w2
    return w


def main():
    t0 = time.time()
    frames = {c: L.load(c) for c in L.CLIENTS}
    classes = sorted(set().union(*[set(f.denial_category) for f in frames.values()]))
    K = len(classes)
    cid = {c: i for i, c in enumerate(classes)}
    dn = [i for i, c in enumerate(classes) if c != 'DEFAULT']
    v = L.vocab(list(frames.values()))
    res = {'key': KEY, 'classes': classes, 'seeds': SEEDS, 'runs': [], 'clusters': []}
    log = lambda *a: print(f'[{time.time() - t0:6.0f}s]', *a, flush=True)
    for seed in SEEDS:
        for c, f in frames.items():
            tr, va, te = L.split(len(f))
            y = f.denial_category.map(cid).values
            X = L.featurize(f, v)
            names, F = carrier_stats(f, tr, classes)
            cmap, k, sil = cluster_carriers(names, F, seed)
            cl = f[KEY].map(cmap).fillna(-1).astype(int).values
            ytr, yva, yte = y[tr], y[va], y[te]
            sl = {'tr': tr, 'va': va, 'te': te}
            # global model and global model with cluster id as a feature
            G = fit_lgb(X[tr], ytr, X[va], yva, K, seed)
            Pg = {s: proba(G, X[sl[s]], K) for s in ('va', 'te')}
            Xc = np.hstack([X, cl[:, None].astype('float32')])
            Gc = fit_lgb(Xc[tr], ytr, Xc[va], yva, K, seed)
            Pgc = {s: proba(Gc, Xc[sl[s]], K) for s in ('va', 'te')}
            # cluster-specific models
            Pc = {s: Pg[s].copy() for s in ('va', 'te')}
            info = []
            for j in range(k):
                mtr = np.arange(tr.start, tr.stop)[cl[tr] == j]
                mva = np.arange(va.start, va.stop)[cl[va] == j]
                nd = int((y[mtr] != cid['DEFAULT']).sum())
                used = len(mtr) >= MIN_CLUSTER_ROWS and nd >= MIN_CLUSTER_DENIED
                rec = {'cluster': j, 'n_carriers': int(sum(1 for x in cmap.values() if x == j)), 'train_rows': int(len(mtr)), 'train_denied': nd, 'used': used}
                if used:
                    m = fit_lgb(X[mtr], y[mtr], X[mva], y[mva], K, seed)
                    for s in ('va', 'te'):
                        rows = np.arange(sl[s].start, sl[s].stop)
                        sel = cl[sl[s]] == j
                        if sel.any():
                            Pc[s][sel] = proba(m, X[rows[sel]], K)
                    te_sel = cl[te] == j
                    if te_sel.any():
                        p = Pc['te'][te_sel].argmax(1)
                        pg = Pg['te'][te_sel].argmax(1)
                        lab = list(range(K))
                        rec['test_rows'] = int(te_sel.sum())
                        rec['macro_f1_cluster_model'] = float(f1_score(yte[te_sel], p, average='macro', labels=lab, zero_division=0))
                        rec['macro_f1_global_model'] = float(f1_score(yte[te_sel], pg, average='macro', labels=lab, zero_division=0))
                info.append(rec)
            res['clusters'].append({'seed': seed, 'client': c, 'k': int(k), 'silhouette': float(sil), 'n_carriers_clustered': len(names), 'clusters': info})
            Pe = {s: ALPHA * Pc[s] + (1 - ALPHA) * Pg[s] for s in ('va', 'te')}
            variants = {'global': Pg, 'global_plus_cluster_id': Pgc, 'cluster_specific': Pc, 'ensemble': Pe}
            for name, P in variants.items():
                for tuned in (False, True):
                    Pt = P['te']
                    if tuned:
                        Pt = Pt * tune_scale(P['va'], yva, K)
                    pred = Pt.argmax(1)
                    r = L.metrics(yte, Pt / Pt.sum(1, keepdims=True), classes)
                    r['per_class_f1'] = {classes[i]: float(x) for i, x in enumerate(f1_score(yte, pred, average=None, labels=list(range(K)), zero_division=0))}
                    r['recall_denied_cats'] = float(np.mean([(pred[yte == i] == i).mean() for i in dn if (yte == i).any()]))
                    res['runs'].append(dict(seed=seed, client=c, model=name + ('_tuned' if tuned else ''), **r))
                    log(seed, c, name + ('_tuned' if tuned else ''), 'acc %.3f macroF1 %.3f deniedF1 %.3f' % (r['acc'], r['macro_f1'], r['macro_f1_denied_cats']))
            json.dump(res, open(L.ROOT / f'results_carrier_{KEY}.json', 'w'))
    log('FINISHED')


if __name__ == '__main__':
    main()
