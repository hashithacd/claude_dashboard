"""Federated simulation of the denial knowledge graph and comparison with local, similar-carrier and centralised graphs.

Each hospital keeps its claims and its own graph. It shares only carrier-level reason and action counts (SharedCounts); the server
sums them, and a hospital uses the sum of the OTHER hospitals' counts as the parent prior of its local carrier nodes.
Time is respected: counts from another hospital only include claims dated before the evaluated hospital's test window.

Run from src/:  python -m knowledge_graph.federated [--top-states 5] [--out results.json]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .data import load_denied, split_by_time
from .evaluate import rank_metrics
from .graph import DenialGraph, SharedCounts

# (name, graph kwargs, sharing: None | (min_count, noise) | 'centralised')
CONFIGS = [
    ('local', {}, None),
    ('local+similar10', {'similar_carriers': 10}, None),
    ('local+similar30', {'similar_carriers': 30}, None),
    ('federated', {}, (0.0, 0.0)),
    ('federated min_count=5', {}, (5.0, 0.0)),
    ('federated min_count=20', {}, (20.0, 0.0)),
    ('federated noise=2', {}, (0.0, 2.0)),
    ('federated noise=5', {}, (0.0, 5.0)),
    ('federated+similar30', {'similar_carriers': 30}, (0.0, 0.0)),
    ('centralised', {}, 'centralised'),
]


def vocabularies(frames: dict[str, pd.DataFrame]) -> tuple[pd.Index, pd.Index]:
    """Label lists (CARC codes and action categories are public code lists), ordered by training frequency."""
    train = pd.concat([f.iloc[split_by_time(len(f))[0]] for f in frames.values()])
    return pd.Index(train.denial_reason.astype(str).value_counts().index), pd.Index(train.denial_category.astype(str).value_counts().index)


def evaluate_target(frames: dict[str, pd.DataFrame], target: str, seed: int = 0) -> list[dict]:
    reasons, actions = vocabularies(frames)
    tr, va, te = split_by_time(len(frames[target]))
    own = frames[target]
    local_train, val, test = own.iloc[tr], own.iloc[va], own.iloc[te]
    tref = test.service_date.iloc[0]
    others = {}
    for name, f in frames.items():
        if name != target:
            ftr = f.iloc[split_by_time(len(f))[0]]
            others[name] = ftr[ftr.service_date < tref]                  # no claim newer than this hospital's test start
    shared_cache: dict = {}

    def shared_for(min_count, noise):
        key = (min_count, noise)
        if key not in shared_cache:
            parts = [DenialGraph().fit(d, reasons=reasons, actions=actions).share_counts(min_count, noise, seed)
                     for d in others.values() if len(d)]
            shared_cache[key] = SharedCounts.merge(parts)
        return shared_cache[key]

    runs = []
    for name, kwargs, sharing in CONFIGS:
        train = pd.concat([local_train] + list(others.values())) if sharing == 'centralised' else local_train
        info = {}
        for task, col, vocab in (('reason', 'denial_reason', reasons), ('action', 'denial_category', actions)):
            g = DenialGraph(path='poe', **kwargs).fit(train, reasons=reasons, actions=actions)
            if isinstance(sharing, tuple):
                g.set_shared(shared_for(*sharing))
                info = shared_for(*sharing).summary()
            g.tune_smoothing(val, target=task)
            y = vocab.get_indexer(test[col].astype(str))
            y = np.where(y < 0, len(vocab), y)
            support = np.append(np.bincount(vocab.get_indexer(local_train[col].astype(str)).clip(min=0), minlength=len(vocab)), 0)
            carrier_n = test.carrier_name.map(local_train.carrier_name.value_counts()).fillna(0).to_numpy()
            P = np.hstack([g.predict_proba(test, task), np.zeros((len(test), 1))])
            runs.append({'hospital': target, 'task': task, 'config': name, 'm': g.smoothing, 'shared': info,
                         **rank_metrics(P, y, support, carrier_n)})
    return runs


def summarise(results: dict) -> pd.DataFrame:
    rows = []
    for state, v in results['hospitals'].items():
        for r in v['runs']:
            rows.append({'task': r['task'], 'config': r['config'], 'hit@1': r['hit@1'], 'hit@3': r['hit@3'], 'mrr': r['mrr'],
                         'rare(1-99) hit@3': np.nanmean([r['by_support'][b]['hit@3'] if r['by_support'][b]['hit@3'] is not None else np.nan
                                                         for b in ('1-9', '10-99')]),
                         'small-carrier(<100) hit@3': np.nanmean([r['by_carrier_size'][b]['hit@3'] if r['by_carrier_size'][b]['hit@3'] is not None
                                                                  else np.nan for b in ('unseen', '1-9', '10-99')])})
    order = [c[0] for c in CONFIGS]
    t = pd.DataFrame(rows).groupby(['task', 'config'], sort=False).mean()
    return t.reindex(pd.MultiIndex.from_product([['reason', 'action'], order]))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--client', default='default')
    ap.add_argument('--top-states', type=int, default=5)
    ap.add_argument('--db', default=None)
    ap.add_argument('--out', default=None)
    a = ap.parse_args()
    df = load_denied(a.client, a.db, top_states=a.top_states)
    frames = {s: d.sort_values('service_date', kind='stable').reset_index(drop=True) for s, d in df.groupby('subscriber_state')}
    results = {'client': a.client, 'hospitals': {}}
    for state in frames:
        results['hospitals'][state] = {'denied_claims': len(frames[state]), 'runs': evaluate_target(frames, state)}
        print(f'{state}: done ({len(frames[state]):,} denied claims)', flush=True)
    if a.out:
        Path(a.out).write_text(json.dumps(results, default=float))
    with pd.option_context('display.width', 200, 'display.float_format', '{:.3f}'.format):
        print(summarise(results))
    return results


if __name__ == '__main__':
    main()
