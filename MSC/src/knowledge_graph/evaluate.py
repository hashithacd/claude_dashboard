"""Chronological evaluation of the denial knowledge graph (ranking metrics over the full label space).

Run from src/:  python -m knowledge_graph.evaluate [--top-states 5] [--client default] [--out results.json]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .data import load_denied, split_by_time
from .graph import ACTION_MODES, DenialGraph

BUCKETS = (('unseen', 0, 0), ('1-9', 1, 9), ('10-99', 10, 99), ('100-999', 100, 999), ('1000+', 1000, 10 ** 9))


def rank_metrics(P: np.ndarray, y: np.ndarray, train_support: np.ndarray, carrier_n: np.ndarray | None = None) -> dict:
    """Ranking metrics. Ties count as ahead of the true class (pessimistic), so unseen labels cannot score by luck."""
    pt = P[np.arange(len(y)), y]
    r = (P >= pt[:, None]).sum(1)
    out = {f'hit@{k}': float((r <= k).mean()) for k in (1, 3, 5, 10)}
    out['mrr'] = float((1.0 / r).mean())
    sup = train_support[y]
    out['by_support'] = {}
    for name, lo, hi in BUCKETS:
        m = (sup >= lo) & (sup <= hi)
        out['by_support'][name] = {'share': float(m.mean()), 'hit@3': float((r[m] <= 3).mean()) if m.any() else None}
    if carrier_n is not None:                    # how many training claims the test claim's carrier has
        out['by_carrier_size'] = {}
        for name, lo, hi in BUCKETS:
            m = (carrier_n >= lo) & (carrier_n <= hi)
            out['by_carrier_size'][name] = {'share': float(m.mean()), 'hit@3': float((r[m] <= 3).mean()) if m.any() else None}
    return out


def evaluate_hospital(df: pd.DataFrame, graph_kwargs: dict | None = None, tune: bool = True) -> list[dict]:
    """Fit on the first 70% of the hospital's claims in time, tune smoothing on the next 10%, score the last 20%."""
    tr, va, te = split_by_time(len(df))
    train, val, test = df.iloc[tr], df.iloc[va], df.iloc[te]
    runs = []
    for task, col, classes_attr in (('reason', 'denial_reason', 'reasons_'), ('action', 'denial_category', 'actions_')):
        for path in ('carrier', 'carrier_dx', 'carrier_prov', 'carrier_dx_prov', 'poe'):
            g = DenialGraph(path=path, **(graph_kwargs or {})).fit(train)
            if tune:
                g.tune_smoothing(val, target=task)
            classes = getattr(g, classes_attr)
            y = classes.get_indexer(test[col].astype(str))
            y = np.where(y < 0, len(classes), y)                       # label never seen in training
            support = np.append(np.bincount(classes.get_indexer(train[col].astype(str)), minlength=len(classes)), 0)
            carrier_n = test.carrier_name.map(train.carrier_name.value_counts()).fillna(0).to_numpy()
            modes = ('direct',) if task == 'reason' or path != 'poe' else ACTION_MODES
            for mode in modes:
                P = g.predict_proba(test, task, action_mode=mode)
                P = np.hstack([P, np.zeros((len(P), 1))])
                runs.append({'task': task, 'path': path, 'action_mode': mode, 'm': g.smoothing, **rank_metrics(P, y, support, carrier_n)})
    return runs


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--client', default='default')
    ap.add_argument('--top-states', type=int, default=5)
    ap.add_argument('--db', default=None)
    ap.add_argument('--group-backoff', action='store_true')
    ap.add_argument('--out', default=None)
    a = ap.parse_args()
    df = load_denied(a.client, a.db, top_states=a.top_states)
    results = {'client': a.client, 'group_backoff': a.group_backoff, 'hospitals': {}}
    for state, d in df.groupby('subscriber_state'):
        d = d.sort_values('service_date', kind='stable').reset_index(drop=True)
        results['hospitals'][state] = {'denied_claims': len(d), 'runs': evaluate_hospital(d, {'group_backoff': a.group_backoff})}
        best = max((r for r in results['hospitals'][state]['runs'] if r['task'] == 'reason'), key=lambda r: r['hit@3'])
        print(f"{state}: {len(d):>7,} denied claims | best reason path {best['path']} hit@3 {best['hit@3']:.3f} mrr {best['mrr']:.3f}")
    if a.out:
        Path(a.out).write_text(json.dumps(results))
    return results


if __name__ == '__main__':
    main()
