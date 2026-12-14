"""Federated learning page: the carrier-level count sharing of the final method and the federated neural trunk."""
import json
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

EXPERIMENTS = Path(__file__).resolve().parent.parent.parent / 'experiments'
COUNTS_FILE = EXPERIMENTS / 'results_kg_federated.json'
TRUNK_FILE = EXPERIMENTS / 'results_fl_rerun.json'

ARM_ORDER = ['local', 'local+similar10', 'local+similar30', 'federated', 'federated min_count=5',
             'federated min_count=20', 'federated noise=2', 'federated noise=5', 'federated+similar30', 'centralised']
SMALL_BUCKETS = ('unseen', '1-9', '10-99')          # carriers with fewer than 100 training claims in the hospital


def _small_carrier_hit3(run: dict):
    """Hit@3 for test claims whose carrier has fewer than 100 training claims in the hospital.

    Same definition as the thesis tables: the unweighted mean of the three size buckets."""
    vals = [run['by_carrier_size'][b]['hit@3'] for b in SMALL_BUCKETS
            if run.get('by_carrier_size', {}).get(b, {}).get('hit@3') is not None]
    return sum(vals) / len(vals) if vals else None


@st.cache_data
def counts_table() -> pd.DataFrame:
    """One row per hospital, task and arm."""
    if not COUNTS_FILE.exists():
        return pd.DataFrame()
    data = json.loads(COUNTS_FILE.read_text())
    rows = []
    for hospital, h in data['hospitals'].items():
        for r in h['runs']:
            rows.append({'hospital': hospital, 'task': r['task'], 'arm': r['config'], 'hit@1': r['hit@1'],
                         'hit@3': r['hit@3'], 'hit@10': r['hit@10'], 'mrr': r['mrr'],
                         'small carriers hit@3': _small_carrier_hit3(r)})
    return pd.DataFrame(rows)


def _counts_tab():
    df = counts_table()
    if df.empty:
        st.info('No count-sharing results found (experiments/results_kg_federated.json).')
        return
    st.markdown('Each hospital builds its own graph and, in the federated arms, adds the **carrier-level counts** of the '
                'other hospitals, restricted to claims dated before its own test window. No claim rows are shared.')
    task = st.radio('Task', ['reason', 'action'], horizontal=True, format_func=lambda t: {'reason': 'Denial reason', 'action': 'Next action'}[t])
    hospital = st.selectbox('Hospital', ['Mean of all hospitals'] + sorted(df.hospital.unique()))
    d = df[df.task == task]
    if hospital == 'Mean of all hospitals':
        d = d.drop(columns='hospital').groupby('arm', as_index=False).mean(numeric_only=True)
    else:
        d = d[d.hospital == hospital].drop(columns=['hospital', 'task'])
    d['order'] = d.arm.map({a: i for i, a in enumerate(ARM_ORDER)})
    d = d.sort_values('order').drop(columns='order').reset_index(drop=True)
    st.dataframe(d.style.format({c: '{:.3f}' for c in d.columns if c != 'arm'}), width='stretch', hide_index=True)

    metric = st.selectbox('Chart metric', ['small carriers hit@3', 'hit@3', 'hit@1', 'hit@10', 'mrr'])
    fig = px.bar(d, x='arm', y=metric, color='arm', text=d[metric].map('{:.3f}'.format))
    fig.update_layout(showlegend=False, xaxis_title=None, yaxis_title=metric, height=420)
    lo = d[metric].min()
    fig.update_yaxes(range=[max(0, lo - 0.05), min(1, d[metric].max() + 0.03)])
    st.plotly_chart(fig, width='stretch')
    st.caption('Small carriers: test claims whose carrier has fewer than 100 training claims in the hospital (mean of the unseen, 1-9 and 10-99 groups). '
               'Suppressing small counts removes most of the gain; noise on the shared counts is not a privacy guarantee. '
               'The centralised arm pools everything and is an upper reference that a federation could not provide.')


@st.cache_data
def trunk_results() -> dict:
    return json.loads(TRUNK_FILE.read_text()) if TRUNK_FILE.exists() else {}


def _history_frame(arm: dict) -> pd.DataFrame:
    rows = []
    for r in arm.get('history', []):
        for cid, m in r.get('client_metrics', {}).items():
            vb, va = m.get('val_before') or {}, m.get('val_after') or {}
            rows.append({'round': r['round'], 'client': cid, 'trunk norm': r.get('global_trunk_norm') if r.get('global_trunk_norm') is not None else float('nan'),
                         'update norm': m.get('delta_norm'), 'val loss before': vb.get('val_loss'),
                         'val loss after': va.get('val_loss'), 'val acc before': vb.get('val_accuracy'),
                         'val acc after': va.get('val_accuracy'), 'val macro-F1 after': va.get('val_macro_f1')})
    return pd.DataFrame(rows)


def _trunk_tab():
    res = trunk_results()
    st.markdown('The dense trunk (256-128-64) of the categorical embedding network is averaged across the three clients '
               '(FedProx). Embedding tables, output heads and the tree classifiers stay local.')
    arms = {k: v for k, v in res.items() if isinstance(v, dict) and 'history' in v}
    if not arms:
        st.info('No neural-trunk run results yet (experiments/results_fl_rerun.json). Run experiments/run_fl_rerun.py.')
        return
    name = st.selectbox('Run', list(arms), index=list(arms).index('fedprox_mu0.01') if 'fedprox_mu0.01' in arms else 0)
    arm = arms[name]
    st.caption(f"Rounds completed: {arm['rounds_done']}" + ('' if arm.get('finished') else ' (run not finished)'))
    h = _history_frame(arm)
    if h.empty:
        return
    iso = res.get('isolated', {})
    c1, c2 = st.columns(2)
    with c1:
        fig = px.line(h, x='round', y='val loss after', color='client', markers=True, title='Validation loss after local training')
        for cid, m in iso.items():
            fig.add_hline(y=m['val_loss'], line_dash='dot', annotation_text=f'{cid} isolated', annotation_position='top left')
        st.plotly_chart(fig, width='stretch')
    with c2:
        fig = go.Figure(go.Scatter(x=h.drop_duplicates('round')['round'], y=h.drop_duplicates('round')['trunk norm'], mode='lines+markers'))
        fig.update_layout(title='Global trunk L2 norm', xaxis_title='round')
        st.plotly_chart(fig, width='stretch')
    st.dataframe(h.style.format({c: '{:.4f}' for c in h.columns if c not in ('round', 'client')}), width='stretch', hide_index=True)

    finished = {k: v for k, v in arms.items() if v.get('finished')}
    if len(finished) > 1:
        st.subheader('Arms compared (last round, mean over clients)')
        rows = []
        for k, v in finished.items():
            last = _history_frame(v)
            last = last[last['round'] == last['round'].max()]
            rows.append({'arm': k, 'mu': v['mu'], 'epsilon per round': v.get('epsilon_per_round'),
                         'total epsilon (advanced)': (v.get('privacy_cost') or {}).get('epsilon_total_advanced'),
                         'val loss': last['val loss after'].mean(), 'val acc': last['val acc after'].mean(),
                         'val macro-F1': last['val macro-F1 after'].mean(), 'trunk norm': last['trunk norm'].iloc[0]})
        if iso:
            rows.insert(0, {'arm': 'isolated (no federation)', 'val loss': sum(m['val_loss'] for m in iso.values()) / len(iso),
                            'val acc': sum(m['val_accuracy'] for m in iso.values()) / len(iso),
                            'val macro-F1': sum(m['val_macro_f1'] for m in iso.values()) / len(iso)})
        st.dataframe(pd.DataFrame(rows), width='stretch', hide_index=True)

    test = res.get('test')
    if test:
        st.subheader('Test set after retraining the classifiers')
        rows = [{'state': s, 'client': c, **m} for s, d in test.items() for c, m in d.items()]
        st.dataframe(pd.DataFrame(rows), width='stretch', hide_index=True)


def render():
    st.markdown('<div class="main-header">🤝 Federated Learning</div>', unsafe_allow_html=True)
    st.markdown('<div class="sub-header">What the hospitals share, and what it gives each of them</div>', unsafe_allow_html=True)
    t1, t2 = st.tabs(['Carrier-level counts (final method)', 'Neural trunk (FedProx)'])
    with t1:
        _counts_tab()
    with t2:
        _trunk_tab()
