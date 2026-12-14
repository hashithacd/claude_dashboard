"""Conformal prediction sets by payer and by class on the leak-free, time-split set-up of leakfree_experiments.py.

The validation window is split in two chronological halves. The first half is used for early stopping of the
classifier, the second half only for calibration, so the calibration claims are not used to fit the model.
Coverage and set size are reported overall, per class (Mondrian and marginal) and per payer.
Usage: python conformal_by_group.py [seeds]   Output: experiments/results_conformal_groups.json
"""
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

SEEDS = [int(s) for s in sys.argv[1:]] or [1, 2, 3]
sys.argv = sys.argv[:1]                      # the imported module reads argv itself
sys.path.insert(0, str(Path(__file__).resolve().parent))
import leakfree_experiments as L             # noqa: E402

ALPHA = 0.1
MIN_PAYER_TEST = 200                          # payers with fewer test claims are pooled into 'other'


def qhat(scores, alpha):
    n = len(scores)
    return np.quantile(scores, min(1.0, math.ceil((n + 1) * (1 - alpha)) / n), method='higher') if n else np.inf


def main():
    t0 = time.time()
    frames = {c: L.load(c) for c in L.CLIENTS}
    classes = sorted(set().union(*[set(f.denial_category) for f in frames.values()]))
    K = len(classes)
    cid = {c: i for i, c in enumerate(classes)}
    default = cid['DEFAULT']
    v = L.vocab(list(frames.values()))
    out = {'alpha': ALPHA, 'seeds': SEEDS, 'min_payer_test': MIN_PAYER_TEST, 'runs': []}
    for c, f in frames.items():
        tr, va, te = L.split(len(f))
        X = L.featurize(f, v)
        y = f.denial_category.map(cid).values
        mid = va.start + (va.stop - va.start) // 2
        va_a, va_b = slice(va.start, mid), slice(mid, va.stop)
        payer_te = f.payer_id.values[te]
        counts = {p: int((payer_te == p).sum()) for p in np.unique(payer_te)}
        keep = [p for p, n in counts.items() if n >= MIN_PAYER_TEST]
        for seed in SEEDS:
            m = L.run_lgb(X[tr], y[tr], X[va_a], y[va_a], K, seed)

            def pad(P, m=m):
                Q = np.zeros((len(P), K))
                Q[:, m.classes_] = P
                return Q
            Pcal, ycal = pad(m.predict_proba(X[va_b])), y[va_b]
            Pte, yte = pad(m.predict_proba(X[te])), y[te]
            s = 1 - Pcal[np.arange(len(ycal)), ycal]
            q = qhat(s, ALPHA)
            sets = (1 - Pte) <= q
            qk = np.array([qhat(s[ycal == k], ALPHA) if (ycal == k).any() else np.inf for k in range(K)])
            msets = (1 - Pte) <= qk[None, :]
            hit = sets[np.arange(len(yte)), yte]
            mhit = msets[np.arange(len(yte)), yte]
            denied = yte != default
            r = {'client': c, 'seed': seed, 'n_cal': int(len(ycal)), 'n_test': int(len(yte)),
                 'marginal': {'coverage': float(hit.mean()), 'set_size': float(sets.sum(1).mean()),
                              'empty_sets': float((sets.sum(1) == 0).mean()),
                              'coverage_denied': float(hit[denied].mean()), 'coverage_default': float(hit[~denied].mean())},
                 'mondrian': {'coverage': float(mhit.mean()), 'set_size': float(msets.sum(1).mean()),
                              'empty_sets': float((msets.sum(1) == 0).mean()),
                              'coverage_denied': float(mhit[denied].mean()), 'coverage_default': float(mhit[~denied].mean())},
                 'payers': {}}
            for p in keep:
                sel = payer_te == p
                r['payers'][str(p)] = {'n': int(sel.sum()), 'denied_rate': float(denied[sel].mean()),
                                       'marginal_cov': float(hit[sel].mean()), 'marginal_size': float(sets[sel].sum(1).mean()),
                                       'mondrian_cov': float(mhit[sel].mean()), 'mondrian_size': float(msets[sel].sum(1).mean())}
            other = ~np.isin(payer_te, keep)
            if other.any():
                r['payers']['other'] = {'n': int(other.sum()), 'denied_rate': float(denied[other].mean()),
                                        'marginal_cov': float(hit[other].mean()), 'marginal_size': float(sets[other].sum(1).mean()),
                                        'mondrian_cov': float(mhit[other].mean()), 'mondrian_size': float(msets[other].sum(1).mean())}
            out['runs'].append(r)
            print(f'[{time.time() - t0:5.0f}s] {c} seed {seed} marginal {r["marginal"]["coverage"]:.3f}/{r["marginal"]["set_size"]:.2f} '
                  f'mondrian {r["mondrian"]["coverage"]:.3f}/{r["mondrian"]["set_size"]:.2f} payers {len(r["payers"])}', flush=True)
        (Path(__file__).resolve().parent / 'results_conformal_groups.json').write_text(json.dumps(out, indent=1))
    print('FINISHED')


if __name__ == '__main__':
    main()
