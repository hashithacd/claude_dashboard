"""Conformal sets for the probabilities of the denial knowledge graph, with coverage by carrier-size group.

The validation window of each hospital is split in two chronological halves: the first tunes the smoothing m, the second
only calibrates the conformal threshold. Score: 1 - p(true label); a label never seen in training has p = 0 and score 1.
Arms: local graph, and graph with the carrier-level counts of the other hospitals (as in the federated comparison).
Run from src/ (or anywhere):  python kg_conformal.py [--top-states 5]   Output: experiments/results_kg_conformal.json
"""
import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

SRC = Path(__file__).resolve().parent.parent / 'src'
sys.path.insert(0, str(SRC))
from knowledge_graph.data import load_denied, split_by_time          # noqa: E402
from knowledge_graph.evaluate import BUCKETS                          # noqa: E402
from knowledge_graph.federated import vocabularies                    # noqa: E402
from knowledge_graph.graph import DenialGraph, SharedCounts           # noqa: E402

ALPHA = 0.1


def threshold(scores, alpha):
    n = len(scores)
    return float(np.quantile(scores, min(1.0, math.ceil((n + 1) * (1 - alpha)) / n), method='higher'))


def run_hospital(frames, target, alpha=ALPHA):
    reasons, actions = vocabularies(frames)
    own = frames[target]
    tr, va, te = split_by_time(len(own))
    train, val, test = own.iloc[tr], own.iloc[va], own.iloc[te]
    mid = len(val) // 2
    val_tune, val_cal = val.iloc[:mid], val.iloc[mid:]
    tref = test.service_date.iloc[0]
    parts = []
    for name, f in frames.items():
        if name != target:
            ftr = f.iloc[split_by_time(len(f))[0]]
            ftr = ftr[ftr.service_date < tref]
            parts.append(DenialGraph().fit(ftr, reasons=reasons, actions=actions).share_counts())
    shared = SharedCounts.merge(parts)
    carrier_n_test = test.carrier_name.map(train.carrier_name.value_counts()).fillna(0).to_numpy()
    runs = []
    for arm in ('local', 'federated'):
        for task, col, vocab in (('reason', 'denial_reason', reasons), ('action', 'denial_category', actions)):
            g = DenialGraph(path='poe').fit(train, reasons=reasons, actions=actions)
            if arm == 'federated':
                g.set_shared(shared)
            g.tune_smoothing(val_tune, target=task)

            def probs(q):
                return np.hstack([g.predict_proba(q, task), np.zeros((len(q), 1))])
            def labels(q):
                y = vocab.get_indexer(q[col].astype(str))
                return np.where(y < 0, len(vocab), y)
            Pc, yc = probs(val_cal), labels(val_cal)
            Pt, yt = probs(test), labels(test)
            s = 1 - Pc[np.arange(len(yc)), yc]
            q = threshold(s, alpha)
            sets = (1 - Pt) <= q
            sets[:, -1] = False                                   # the 'unseen' column is not a label that can be output
            hit = sets[np.arange(len(yt)), yt]
            size = sets.sum(1)
            r = {'hospital': target, 'arm': arm, 'task': task, 'q': q, 'n_cal': int(len(yc)), 'n_test': int(len(yt)), 'm': g.smoothing,
                 'coverage': float(hit.mean()), 'set_size': float(size.mean()), 'median_set_size': float(np.median(size)),
                 'empty': float((size == 0).mean()), 'by_carrier_size': {}}
            for name, lo, hi in BUCKETS:
                msk = (carrier_n_test >= lo) & (carrier_n_test <= hi)
                if msk.any():
                    r['by_carrier_size'][name] = {'share': float(msk.mean()), 'coverage': float(hit[msk].mean()), 'set_size': float(size[msk].mean())}
            runs.append(r)
    return runs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--client', default='default')
    ap.add_argument('--top-states', type=int, default=5)
    ap.add_argument('--out', default=None, help='JSON output (default: results_kg_conformal.json beside this script)')
    a = ap.parse_args()
    df = load_denied(a.client, None, top_states=a.top_states)
    frames = {s: d.sort_values('service_date', kind='stable').reset_index(drop=True) for s, d in df.groupby('subscriber_state')}
    out = {'alpha': ALPHA, 'runs': []}
    for s in frames:
        out['runs'] += run_hospital(frames, s)
        r = [x for x in out['runs'] if x['hospital'] == s]
        print(s, ' | '.join(f"{x['arm'][:3]} {x['task'][:3]} cov {x['coverage']:.3f} size {x['set_size']:.1f}" for x in r), flush=True)
    Path(a.out or Path(__file__).resolve().parent / 'results_kg_conformal.json').write_text(json.dumps(out, default=float))


if __name__ == '__main__':
    main()
