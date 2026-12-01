"""Knowledge Graph page: carrier-first denial reason and action suggestions with the evidence behind them."""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from knowledge_graph import DenialGraph, SharedCounts, load_carc_descriptions, load_denied

KIND_COLOURS = {'carrier': '#1f77b4', 'context': '#17becf', 'similar': '#ff7f0e', 'reason': '#d62728', 'group': '#7f7f7f', 'action': '#2ca02c'}


@st.cache_data(show_spinner='Loading denied claims...')
def _denied(client_id: str) -> pd.DataFrame:
    return load_denied(client_id)


@st.cache_resource(show_spinner='Building the knowledge graph...')
def _graph(client_id: str, hospital: str, path: str, smoothing: float, half_life: float, group_backoff: bool,
           similar_k: int, federated: bool):
    alldf = _denied(client_id)
    df = alldf if hospital == 'All hospitals' else alldf[alldf.subscriber_state == hospital]
    reasons = pd.Index(alldf.denial_reason.astype(str).value_counts().index)
    actions = pd.Index(alldf.denial_category.astype(str).value_counts().index)
    g = DenialGraph(smoothing=smoothing, half_life_days=half_life or None, group_backoff=group_backoff, path=path,
                    similar_carriers=similar_k)
    g.descriptions = load_carc_descriptions()
    g.fit(df, reasons=reasons, actions=actions)
    if federated and hospital != 'All hospitals':           # each other hospital shares carrier-level counts only
        top = set(alldf.subscriber_state.value_counts().index[:10])
        parts = [DenialGraph().fit(d, reasons=reasons, actions=actions).share_counts()
                 for state, d in alldf.groupby('subscriber_state') if state != hospital and state in top]
        if parts:
            g.set_shared(SharedCounts.merge(parts))
    return g


def _figure(graph, layout_seed: int = 7) -> go.Figure:
    import networkx as nx
    pos = nx.spring_layout(graph, seed=layout_seed, k=0.9)
    ex, ey = [], []
    for u, v in graph.edges():
        ex += [pos[u][0], pos[v][0], None]
        ey += [pos[u][1], pos[v][1], None]
    fig = go.Figure(go.Scatter(x=ex, y=ey, mode='lines', line=dict(width=1, color='#bbbbbb'), hoverinfo='none'))
    for kind, colour in KIND_COLOURS.items():
        nodes = [n for n, d in graph.nodes(data=True) if d.get('kind') == kind]
        if nodes:
            fig.add_trace(go.Scatter(x=[pos[n][0] for n in nodes], y=[pos[n][1] for n in nodes], mode='markers+text', name=kind,
                                     text=nodes, textposition='top center', marker=dict(size=16, color=colour)))
    fig.update_layout(height=520, showlegend=True, xaxis=dict(visible=False), yaxis=dict(visible=False),
                      margin=dict(l=10, r=10, t=10, b=10))
    return fig


def render():
    st.markdown('<p class="main-header">🕸️ Knowledge Graph</p>', unsafe_allow_html=True)
    st.markdown('<p class="sub-header">Carrier-first denial reason and action suggestions, with the claim counts behind them</p>',
                unsafe_allow_html=True)

    with st.sidebar.expander('Knowledge graph settings', expanded=False):
        client_id = st.text_input('Client', 'default')
        path = st.selectbox('Drill-down path', ['poe', 'carrier', 'carrier_dx', 'carrier_prov', 'carrier_dx_prov'],
                            help='poe = carrier, then diagnosis and provider evidence combined')
        smoothing = st.select_slider('Smoothing (higher = stay closer to the carrier)', [3.0, 10.0, 30.0], value=10.0)
        half_life = st.select_slider('Recency half-life, days (0 = off)', [0, 90, 180, 365], value=0)
        group_backoff = st.checkbox('Use reason-group back-off', value=False)
        similar_k = st.select_slider('Borrow from similar carriers (0 = off)', [0, 10, 30], value=0)
        federated = st.checkbox('Add carrier counts shared by the other hospitals', value=False,
                                help='Each other hospital shares carrier-level counts only; needs a single hospital selected')

    denied = _denied(client_id)
    if denied.empty:
        st.warning(f"No denied claims found for client '{client_id}'.")
        return
    states = denied.subscriber_state.value_counts()
    hospital = st.selectbox('Hospital (subscriber state)', ['All hospitals'] + states.index[:10].tolist())
    graph = _graph(client_id, hospital, path, float(smoothing), float(half_life), group_backoff, int(similar_k), federated)

    s = graph.stats()
    c = st.columns(5)
    c[0].metric('Denied claims', f"{s['claims']:,}")
    c[1].metric('Carriers', f"{s['carriers']:,}")
    c[2].metric('Reason nodes', f"{s['reasons']:,}")
    c[3].metric('Action nodes', f"{s['actions']:,}")
    c[4].metric('Edges', f"{s['reason_edges'] + s['action_edges']:,}")

    st.markdown('### Score a claim')
    status = st.radio('Claim status', ['Denied (denial code available)', 'Paid'], horizontal=True)
    if status == 'Paid':
        st.success('Flagged as paid. Paid claims are not scored and are not part of the graph.')
        return

    sub = denied if hospital == 'All hospitals' else denied[denied.subscriber_state == hospital]
    carriers = graph.carriers_.index.tolist()
    left, mid, right = st.columns(3)
    carrier = left.selectbox('Carrier', carriers, format_func=lambda x: f"{x}  ({int(graph.carriers_.loc[x, 'claims']):,} claims)")
    csub = sub[sub.carrier_name == carrier]
    dx_options = ['(any)'] + csub.diagnosis_code.value_counts().index.tolist()[:200]
    pr_options = ['(any)'] + csub.provider_id.value_counts().index.tolist()
    diagnosis = mid.selectbox('Diagnosis', dx_options)
    provider = right.selectbox('Provider', pr_options)
    dx = None if diagnosis == '(any)' else diagnosis
    pr = None if provider == '(any)' else provider

    reasons = graph.suggest(carrier, dx, pr, 'reason', top=10)
    ev = reasons.evidence
    e = st.columns(4)
    e[0].metric('Carrier claims', f"{ev['carrier']:,.0f}")
    e[1].metric('Carrier + diagnosis', f"{ev['carrier_dx']:,.0f}" if dx else '-')
    e[2].metric('Carrier + provider', f"{ev['carrier_prov']:,.0f}" if pr else '-')
    e[3].metric('Full context', f"{ev['carrier_dx_prov']:,.0f}" if dx and pr else '-')
    if reasons.note:
        st.warning(reasons.note)
    if similar_k:
        nb = graph.similar_to(carrier, 5)
        if not nb.empty:
            st.caption('Most similar carriers (by denial behaviour): ' + ', '.join(
                f"{r.carrier} ({r.similarity:.2f}, {int(r.claims):,} claims)" for r in nb.itertuples()))

    t1, t2 = st.columns(2)
    with t1:
        st.markdown('#### Likely denial reasons')
        tbl = reasons.table.rename(columns={'code': 'Reason', 'probability': 'Probability', 'claims_at_carrier': 'Carrier claims with reason',
                                            'claims_in_full_context': 'Context claims with reason', 'description': 'Description'})
        st.dataframe(tbl[['rank', 'Reason', 'Probability', 'Carrier claims with reason', 'Context claims with reason', 'Description']]
                     .style.format({'Probability': '{:.1%}', 'Carrier claims with reason': '{:,.0f}', 'Context claims with reason': '{:,.0f}'}),
                     hide_index=True, width='stretch')
    with t2:
        st.markdown('#### Likely follow-up actions')
        known = st.selectbox('Reason already known?', ['(not known)'] + reasons.table.code.tolist() +
                             [r for r in graph.reasons_[:50] if r not in set(reasons.table.code)])
        act = graph.suggest(carrier, dx, pr, 'action', top=8, reason=None if known == '(not known)' else known)
        st.dataframe(act.table[['rank', 'code', 'probability', 'claims_at_carrier']]
                     .rename(columns={'code': 'Action', 'probability': 'Probability', 'claims_at_carrier': 'Carrier claims with action'})
                     .style.format({'Probability': '{:.1%}', 'Carrier claims with action': '{:,.0f}'}),
                     hide_index=True, width='stretch')

    st.markdown('### Evidence graph')
    st.caption('Carrier and its refinements, the top reasons with their group, and the actions each reason led to in this hospital.')
    st.plotly_chart(_figure(graph.to_networkx(carrier, dx, pr)), width='stretch')

    with st.expander('Export the graph for other tools'):
        if st.button('Write Parquet edge tables'):
            from pathlib import Path
            out = Path(__file__).resolve().parent.parent / 'data' / 'results' / 'knowledge_graph'
            files = graph.export_edges(out)
            st.success(f'Wrote {len(files)} files to {out}')
