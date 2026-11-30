"""Leak-free, time-split, multi-seed experiments for the thesis (standalone; reads src/data/claims_database.db).
Features are pre-adjudication only (no allowed/paid/denied amounts, no processed date, no days_to_process, no denial_reason).
Outputs experiments/results.json. Usage: python leakfree_experiments.py [seeds] """
import sqlite3, json, sys, time, math, warnings
from pathlib import Path
import numpy as np, pandas as pd
import lightgbm as lgb
from sklearn.metrics import f1_score, accuracy_score, roc_auc_score
warnings.filterwarnings('ignore')
ROOT = Path(__file__).resolve().parent
DB = ROOT.parent / 'src' / 'data' / 'claims_database.db'
CLIENTS = ['hospital_a', 'hospital_b', 'hospital_c']
SEEDS = [int(s) for s in sys.argv[1:]] or [1, 2, 3, 4, 5]
CATS = ['carrier_name', 'payer_id', 'procedure_code', 'diagnosis_code', 'place_of_service', 'subscriber_gender', 'subscriber_state', 'provider_id']
NUMS = ['claim_amount', 'subscriber_age', 'units', 'service_duration', 'days_to_submission', 'month', 'dow', 't']
TOPK = 60
LEAKY = ['allowed_amount', 'paid_amount', 'days_to_process']


def load(client, cap=None):
    c = sqlite3.connect(DB)
    d = pd.read_sql(f"select claim_amount,allowed_amount,paid_amount,days_to_process,service_date,submission_date,{','.join(CATS)},"
                    f"subscriber_age,units,service_duration,denial_category from claims where client_id='{client}'", c)
    d['service_date'] = pd.to_datetime(d.service_date)
    d['submission_date'] = pd.to_datetime(d.submission_date)
    d = d.sort_values('service_date', kind='stable').reset_index(drop=True)
    if cap and len(d) > cap:
        d = d.iloc[np.sort(np.random.RandomState(0).choice(len(d), cap, replace=False))].reset_index(drop=True)
    d['days_to_submission'] = (d.submission_date - d.service_date).dt.days
    d['month'] = d.service_date.dt.month
    d['dow'] = d.service_date.dt.dayofweek
    d['t'] = (d.service_date - d.service_date.min()).dt.days / 365.0
    for k in CATS:
        d[k] = d[k].astype(str)
    return d


def split(n):  # chronological 70/10/20
    a, b = int(.7 * n), int(.8 * n)
    return slice(0, a), slice(a, b), slice(b, n)


def vocab(frames):  # shared code-set vocabulary, top-K by pooled TRAIN frequency
    v = {}
    for k in CATS:
        s = pd.concat([f.iloc[split(len(f))[0]][k] for f in frames]).value_counts()
        v[k] = list(s.index[:TOPK])
    return v


def featurize(d, v, leaky=False):
    cols = [d[NUMS].astype('float32').values]
    if leaky:
        cols.append(d[LEAKY].astype('float32').values)
        cols.append((d.paid_amount / d.claim_amount.clip(lower=1)).values[:, None].astype('float32'))
    for k in CATS:
        m = np.zeros((len(d), len(v[k]) + 1), 'float32')
        idx = {x: i for i, x in enumerate(v[k])}
        j = d[k].map(lambda x: idx.get(x, len(v[k]))).values
        m[np.arange(len(d)), j] = 1
        cols.append(m)
    return np.hstack(cols)


def metrics(y, P, classes):
    pred = P.argmax(1)
    r = {'acc': accuracy_score(y, pred),
         'macro_f1': f1_score(y, pred, average='macro', labels=list(range(len(classes))), zero_division=0),
         'weighted_f1': f1_score(y, pred, average='weighted', zero_division=0)}
    yb = (y != classes.index('DEFAULT')).astype(int)
    pb = 1 - P[:, classes.index('DEFAULT')]
    r['auc_denied'] = roc_auc_score(yb, pb) if yb.min() != yb.max() else float('nan')
    r['majority_acc'] = float(np.bincount(y).max() / len(y))
    dn = [i for i, c in enumerate(classes) if c != 'DEFAULT']
    r['macro_f1_denied_cats'] = f1_score(y, pred, average='macro', labels=dn, zero_division=0)
    return r


def run_lgb(Xtr, ytr, Xva, yva, K, seed):
    w = (np.bincount(ytr, minlength=K) + 1.0) ** -0.5
    sw = w[ytr] / w[ytr].mean()
    m = lgb.LGBMClassifier(objective='multiclass', n_estimators=250, learning_rate=0.08, num_leaves=31, colsample_bytree=0.5,
                           subsample=0.8, subsample_freq=1, min_child_samples=30, random_state=seed, n_jobs=8, verbose=-1)
    m.fit(Xtr, ytr, sample_weight=sw, eval_set=[(Xva, yva)], callbacks=[lgb.early_stopping(25, verbose=False)])
    return m


def conformal(Pcal, ycal, Ptest, ytest, alpha=0.1):
    K = Pcal.shape[1]
    s = 1 - Pcal[np.arange(len(ycal)), ycal]
    n = len(s)
    q = np.quantile(s, min(1, math.ceil((n + 1) * (1 - alpha)) / n), method='higher')
    sets = (1 - Ptest) <= q
    out = {'marginal': {'coverage': float(sets[np.arange(len(ytest)), ytest].mean()), 'avg_set_size': float(sets.sum(1).mean())}}
    qk = np.full(K, np.inf)
    for k in range(K):
        sk = s[ycal == k]
        nk = len(sk)
        if nk:
            qk[k] = np.quantile(sk, min(1, math.ceil((nk + 1) * (1 - alpha)) / nk), method='higher')
    msets = (1 - Ptest) <= qk[None, :]
    out['mondrian'] = {'coverage': float(msets[np.arange(len(ytest)), ytest].mean()), 'avg_set_size': float(msets.sum(1).mean())}
    out['per_class_cov_marginal'] = {int(k): float(sets[ytest == k, k].mean()) for k in range(K) if (ytest == k).any()}
    out['per_class_cov_mondrian'] = {int(k): float(msets[ytest == k, k].mean()) for k in range(K) if (ytest == k).any()}
    out['per_class_n'] = {int(k): int((ytest == k).sum()) for k in range(K) if (ytest == k).any()}
    return out


# ---------- softmax regression + federated (FedAvg / FedProx, optional client-level DP) ----------
def softmax(Z):
    Z = Z - Z.max(1, keepdims=True)
    E = np.exp(Z)
    return E / E.sum(1, keepdims=True)


def sgd(W, X, y, cw, epochs, lr, rng, mu=0.0, W0=None, bs=512, l2=1e-4):
    n = len(y)
    for _ in range(epochs):
        idx = rng.permutation(n)
        for i in range(0, n, bs):
            b = idx[i:i + bs]
            P = softmax(X[b] @ W)
            P[np.arange(len(b)), y[b]] -= 1
            P *= cw[y[b]][:, None]
            g = X[b].T @ P / len(b) + l2 * W
            if mu:
                g += mu * (W - W0)
            W = W - lr * g
    return W


def eps_for(z, T, delta=1e-5):  # RDP of Gaussian mechanism, full participation, T rounds -> (eps, delta)
    a = np.arange(2, 512)
    return float(np.min(T * a / (2 * z * z) + np.log(1 / delta) / (a - 1)))


def noise_for(eps, T):
    lo, hi = 0.05, 1e4
    for _ in range(80):
        mid = math.sqrt(lo * hi)
        if eps_for(mid, T) > eps:
            lo = mid
        else:
            hi = mid
    return hi


def fed_train(parts, K, d, seed, rounds=20, local=2, mu=0.0, eps=None, clip=1.0, lr=0.1):
    rng = np.random.RandomState(seed)
    W = np.zeros((d, K), 'float32')
    z = noise_for(eps, rounds) if eps else 0.0
    cws = []
    for _, y in parts:
        c = (np.bincount(y, minlength=K) + 1.0) ** -0.5
        cws.append(c / c[y].mean())
    for r in range(rounds):
        ups = []
        for (X, y), cw in zip(parts, cws):
            Wl = sgd(W.copy(), X, y, cw, local, lr, rng, mu=mu, W0=W)
            u = Wl - W
            if eps:
                u = u * min(1.0, clip / (np.linalg.norm(u) + 1e-12))
            ups.append(u)
        if eps:
            agg = (np.sum(ups, 0) + rng.normal(0, z * clip, W.shape).astype('float32')) / len(parts)
        else:
            agg = np.mean(ups, 0)
        W = W + agg
    return W, z


def main():
    t0 = time.time()
    res = {'seeds': SEEDS, 'runs': []}
    frames = {c: load(c) for c in CLIENTS}
    classes = sorted(set().union(*[set(f.denial_category) for f in frames.values()]))
    K = len(classes)
    res['classes'] = classes
    cid = {c: i for i, c in enumerate(classes)}
    v = vocab(list(frames.values()))
    data = {}
    for c, f in frames.items():
        tr, va, te = split(len(f))
        y = f.denial_category.map(cid).values
        data[c] = dict(X=featurize(f, v), XL=featurize(f, v, leaky=True), y=y, tr=tr, va=va, te=te, n=len(f),
                       date_te=str(f.service_date.iloc[te.start].date()))
    res['split'] = {c: {'n': d['n'], 'test_starts': d['date_te']} for c, d in data.items()}
    res['denial_rate'] = {c: float((d['y'] != cid['DEFAULT']).mean()) for c, d in data.items()}

    def log(*a):
        print(f'[{time.time() - t0:6.0f}s]', *a, flush=True)

    for seed in SEEDS:
        for c, d in data.items():
            for tag, key in [('lgb_local', 'X'), ('lgb_local_LEAKY', 'XL')]:
                X = d[key]
                m = run_lgb(X[d['tr']], d['y'][d['tr']], X[d['va']], d['y'][d['va']], K, seed)

                def pad(P, m=m):
                    Q = np.zeros((len(P), K))
                    Q[:, m.classes_] = P
                    return Q
                Pte = pad(m.predict_proba(X[d['te']]))
                r = dict(seed=seed, client=c, model=tag, **metrics(d['y'][d['te']], Pte, classes))
                if tag == 'lgb_local':
                    r['conformal'] = conformal(pad(m.predict_proba(X[d['va']])), d['y'][d['va']], Pte, d['y'][d['te']])
                res['runs'].append(r)
                log(seed, c, tag, round(r['acc'], 3), round(r['macro_f1'], 3), round(r['auc_denied'], 3))
        allX = {c: d['X'] for c, d in data.items()}
        stack = np.vstack([allX[c][data[c]['tr']] for c in CLIENTS])
        mu_, sd_ = stack.mean(0), stack.std(0) + 1e-6
        del stack
        Z = {c: np.hstack([((allX[c] - mu_) / sd_).astype('float32'), np.ones((len(allX[c]), 1), 'float32')]) for c in CLIENTS}
        dd = Z[CLIENTS[0]].shape[1]
        parts = [(Z[c][data[c]['tr']], data[c]['y'][data[c]['tr']]) for c in CLIENTS]

        def evalW(W, tag, extra=None):
            for c in CLIENTS:
                P = softmax(Z[c][data[c]['te']] @ W)
                r = dict(seed=seed, client=c, model=tag, **metrics(data[c]['y'][data[c]['te']], P, classes))
                if extra:
                    r.update(extra)
                res['runs'].append(r)
            log(seed, tag, 'done')
        rng = np.random.RandomState(seed)
        for i, c in enumerate(CLIENTS):
            X, y = parts[i]
            cw = (np.bincount(y, minlength=K) + 1.0) ** -0.5
            cw = cw / cw[y].mean()
            W = sgd(np.zeros((dd, K), 'float32'), X, y, cw, 20, 0.1, rng)
            P = softmax(Z[c][data[c]['te']] @ W)
            res['runs'].append(dict(seed=seed, client=c, model='softmax_local', **metrics(data[c]['y'][data[c]['te']], P, classes)))
        log(seed, 'softmax_local done')
        Xp = np.vstack([p[0] for p in parts])
        yp = np.concatenate([p[1] for p in parts])
        cw = (np.bincount(yp, minlength=K) + 1.0) ** -0.5
        cw = cw / cw[yp].mean()
        evalW(sgd(np.zeros((dd, K), 'float32'), Xp, yp, cw, 20, 0.1, rng), 'softmax_central')
        del Xp
        W, _ = fed_train(parts, K, dd, seed, mu=0.0)
        evalW(W, 'fedavg')
        W, _ = fed_train(parts, K, dd, seed, mu=0.01)
        evalW(W, 'fedprox_mu0.01')
        for eps in [8, 4, 1]:
            W, z = fed_train(parts, K, dd, seed, mu=0.01, eps=eps)
            evalW(W, f'fedprox_dp_eps{eps}', {'eps': eps, 'noise_multiplier': z})
        json.dump(res, open(ROOT / 'results.json', 'w'))
    fd = load('default', cap=150000)
    tr, va, te = split(len(fd))
    yd = fd.denial_category.map(cid).values
    X = featurize(fd, vocab([fd]))
    for seed in SEEDS:
        m = run_lgb(X[tr], yd[tr], X[va], yd[va], K, seed)

        def pad(P, m=m):
            Q = np.zeros((len(P), K))
            Q[:, m.classes_] = P
            return Q
        P = pad(m.predict_proba(X[te]))
        r = dict(seed=seed, client='default', model='lgb_local', **metrics(yd[te], P, classes))
        r['conformal'] = conformal(pad(m.predict_proba(X[va])), yd[va], P, yd[te])
        res['runs'].append(r)
        log('default', seed, round(r['acc'], 3), round(r['macro_f1'], 3))
    res['default'] = {'n_used': len(fd), 'denial_rate': float((yd != cid['DEFAULT']).mean())}
    json.dump(res, open(ROOT / 'results.json', 'w'))
    log('FINISHED')


if __name__ == '__main__':
    main()
