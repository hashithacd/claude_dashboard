"""Privacy-utility sweep of the linear federated model of leakfree_experiments.py at larger privacy budgets.

Same data, split, features, clipping (L2 norm 1), 20 rounds and accountant as the main script; only epsilon changes.
Usage: python fed_noise_sweep.py [seeds]   Output: experiments/results_fed_noise_sweep.json
"""
import json
import sys
import time
from pathlib import Path

import numpy as np

SEEDS = [int(s) for s in sys.argv[1:]] or [1, 2, 3]
sys.argv = sys.argv[:1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import leakfree_experiments as L   # noqa: E402

EPS = [32, 128, 512, 2048, None]   # None = no noise, for reference


def main():
    t0 = time.time()
    frames = {c: L.load(c) for c in L.CLIENTS}
    classes = sorted(set().union(*[set(f.denial_category) for f in frames.values()]))
    K = len(classes)
    cid = {c: i for i, c in enumerate(classes)}
    v = L.vocab(list(frames.values()))
    data = {}
    for c, f in frames.items():
        tr, va, te = L.split(len(f))
        data[c] = dict(X=L.featurize(f, v), y=f.denial_category.map(cid).values, tr=tr, te=te)
    stack = np.vstack([data[c]['X'][data[c]['tr']] for c in L.CLIENTS])
    mu_, sd_ = stack.mean(0), stack.std(0) + 1e-6
    del stack
    Z = {c: np.hstack([((data[c]['X'] - mu_) / sd_).astype('float32'), np.ones((len(data[c]['X']), 1), 'float32')]) for c in L.CLIENTS}
    dd = Z[L.CLIENTS[0]].shape[1]
    parts = [(Z[c][data[c]['tr']], data[c]['y'][data[c]['tr']]) for c in L.CLIENTS]
    out = {'seeds': SEEDS, 'eps': [e for e in EPS], 'rounds': 20, 'clip': 1.0, 'delta': 1e-5, 'runs': []}
    for seed in SEEDS:
        for eps in EPS:
            W, z = L.fed_train(parts, K, dd, seed, mu=0.01, eps=eps)
            for c in L.CLIENTS:
                P = L.softmax(Z[c][data[c]['te']] @ W)
                r = dict(seed=seed, client=c, eps=eps, noise_multiplier=float(z), **L.metrics(data[c]['y'][data[c]['te']], P, classes))
                out['runs'].append(r)
            print(f'[{time.time() - t0:5.0f}s] seed {seed} eps {eps} z={z:.2f}', flush=True)
        (Path(__file__).resolve().parent / 'results_fed_noise_sweep.json').write_text(json.dumps(out))
    print('FINISHED')


if __name__ == '__main__':
    main()
