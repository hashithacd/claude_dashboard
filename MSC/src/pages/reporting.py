"""Results & Reporting page: reads only from the local results store (DB / parquet).
Nothing here trains or evaluates a model."""
import json
import streamlit as st
import pandas as pd
import plotly.express as px

from utils import results_store as rs


def _export(df: pd.DataFrame, name: str):
    """CSV and LaTeX downloads for a table (for the thesis)."""
    c1, c2 = st.columns(2)
    c1.download_button("Download CSV", df.to_csv(index=False).encode(), f"{name}.csv", "text/csv",
                       key=f"csv_{name}")
    c2.download_button("Download LaTeX", df.to_latex(index=False, float_format="%.4f").encode(),
                       f"{name}.tex", key=f"tex_{name}")


def _show(df, name):
    st.dataframe(df, use_container_width=True, hide_index=True)
    _export(df, name)


def render():
    st.markdown('<p class="main-header">📑 Results & Reporting</p>', unsafe_allow_html=True)
    st.markdown('<p class="sub-header">Loaded from the local database; no model is re-run</p>',
                unsafe_allow_html=True)

    runs = rs.load('exp_runs')
    if runs.empty:
        st.info("No results stored yet. Train a client or run `python app.py fl-experiment ...`; "
                "results appear here automatically.")
        return
    metrics = rs.load('exp_metrics')

    c1, c2 = st.columns([3, 1])
    c1.caption(f"{len(runs)} stored runs. Parquet copies: data/results/*.parquet")
    if c2.button("Refresh claim summaries"):
        for cid in rs.load_frame('claim_summary')['client_id'].unique() \
                if rs.load_frame('claim_summary') is not None else []:
            rs.refresh_claim_aggregates(cid)
        st.rerun()

    tabs = st.tabs(["Runs", "Model performance", "Per-class & confusion", "Clusters",
                    "Federated learning", "Ablation & privacy", "Timings", "Data summary"])

    # ---- Runs
    with tabs[0]:
        _show(runs.sort_values('started_at', ascending=False), "runs")

    # ---- Model performance (latest train run per client)
    with tabs[1]:
        tr = runs[runs.kind == 'train'].sort_values('started_at').groupby('client_id').tail(1)
        m = metrics[(metrics.run_id.isin(tr.run_id)) & (metrics.scope == 'test')]
        if m.empty:
            st.info("No test metrics from training yet.")
        else:
            wide = m.pivot_table(index='client_id', columns='metric', values='value').reset_index()
            _show(wide, "test_metrics_by_client")
            show = [c for c in ['accuracy', 'f1_macro', 'f1_weighted', 'precision_macro',
                                'recall_macro'] if c in wide.columns]
            fig = px.bar(wide.melt('client_id', show), x='metric', y='value', color='client_id',
                         barmode='group', title='Test metrics per client')
            st.plotly_chart(fig, use_container_width=True)
        conf = metrics[metrics.scope == 'conformal']
        if not conf.empty:
            st.subheader("Conformal prediction")
            _show(conf.pivot_table(index='run_id', columns='metric', values='value').reset_index(),
                  "conformal")

    # ---- Per-class and confusion
    with tabs[2]:
        cm_runs = rs.load('exp_class_metrics')
        if cm_runs.empty:
            st.info("No per-class results yet.")
        else:
            rid = st.selectbox("Run", cm_runs.run_id.unique()[::-1], key="pc_run")
            pc = cm_runs[cm_runs.run_id == rid].sort_values('support', ascending=False)
            _show(pc[['class_name', 'precision', 'recall', 'f1', 'support']], f"per_class_{rid}")
            fig = px.bar(pc, x='class_name', y=['precision', 'recall', 'f1'], barmode='group',
                         title='Per-class scores')
            st.plotly_chart(fig, use_container_width=True)
            cf = rs.load('exp_confusion', run_id=rid)
            if not cf.empty:
                mat = cf.pivot_table(index='true_class', columns='pred_class', values='count',
                                     fill_value=0)
                norm = st.checkbox("Row-normalise", True)
                z = mat.div(mat.sum(axis=1), axis=0) if norm else mat
                st.plotly_chart(px.imshow(z, text_auto='.2f' if norm else True, aspect='auto',
                                          color_continuous_scale='Blues',
                                          labels=dict(x='Predicted', y='True'),
                                          title='Confusion matrix'), use_container_width=True)

    # ---- Clusters
    with tabs[3]:
        cl = metrics[metrics.scope.str.startswith('cluster_')].copy()
        if cl.empty:
            st.info("No per-cluster results yet.")
        else:
            cl[['cluster', 'model']] = cl.scope.str.replace('cluster_', '').str.split('/', expand=True)
            acc = cl[cl.metric == 'test_accuracy']
            _show(acc[['run_id', 'client_id', 'cluster', 'model', 'value']]
                  .rename(columns={'value': 'test_accuracy'}), "cluster_accuracy")
            st.plotly_chart(px.bar(acc, x='cluster', y='value', color='model', barmode='group',
                                   facet_col='client_id', title='Test accuracy per cluster'),
                            use_container_width=True)

    # ---- Federated learning
    with tabs[4]:
        fl = runs[runs.kind == 'fl']
        base = metrics[metrics.run_id.isin(runs[runs.kind == 'baseline'].run_id)]
        if fl.empty:
            st.info("No federated runs stored yet (`app.py fl-experiment`).")
        else:
            fl = fl.assign(label=fl.config.apply(lambda c: _cfg_label(c)))
            pick = st.selectbox("FL run", fl.run_id[::-1],
                                format_func=lambda r: f"{r}  ({fl.set_index('run_id').label[r]})")
            r = metrics[(metrics.run_id == pick) & (metrics.metric.isin(['accuracy', 'f1_weighted']))]
            st.plotly_chart(px.line(r, x='round', y='value', color='client_id', facet_col='metric',
                                    markers=True, title='Convergence per client'),
                            use_container_width=True)
            last = r[r['round'] == r['round'].max()].pivot_table(index='client_id', columns='metric',
                                                                  values='value')
            if not base.empty:
                b = base[base.metric.isin(['accuracy', 'f1_weighted'])].sort_values('run_id') \
                    .groupby(['client_id', 'metric']).value.last().unstack().add_prefix('baseline_')
                last = last.join(b)
                for k in ('accuracy', 'f1_weighted'):
                    if f'baseline_{k}' in last:
                        last[f'delta_{k}'] = last[k] - last[f'baseline_{k}']
            _show(last.reset_index(), f"fl_vs_baseline_{pick}")

    # ---- Ablation / privacy-utility
    with tabs[5]:
        ab = rs.load_frame('ablation')
        if ab is None or ab.empty:
            st.info("No ablation stored yet (`fl-experiment --ablation`).")
        else:
            _show(ab, "ablation")
            ab['eps'] = ab['dp_epsilon'].fillna(float('inf')).astype(str).replace('inf', 'no DP')
            st.plotly_chart(px.line(ab, x='eps', y='final_global_accuracy', color='mu', markers=True,
                                    title='Privacy-utility: accuracy vs epsilon'),
                            use_container_width=True)

    # ---- Timings
    with tabs[6]:
        tm = rs.load('exp_timings')
        if tm.empty:
            st.info("No timings yet.")
        else:
            tm = tm.merge(runs[['run_id', 'client_id']], on='run_id', how='left')
            _show(tm, "timings")
            st.plotly_chart(px.bar(tm, x='step', y='seconds', color='client_id',
                                   title='Training step durations (s)'), use_container_width=True)
            tot = runs[runs.kind == 'train'][['run_id', 'client_id', 'seconds']]
            if not tot.empty:
                st.caption("Total wall-clock per training run")
                _show(tot, "train_total_time")

    # ---- Cached claim summary (parquet)
    with tabs[7]:
        cs = rs.load_frame('claim_summary')
        if cs is None:
            st.info("Claim summary is created after the first training run.")
        else:
            cid = st.selectbox("Client", sorted(cs.client_id.unique()))
            d = cs[cs.client_id == cid]
            g = d.groupby('denial_status', as_index=False).n.sum()
            st.plotly_chart(px.pie(g, names='denial_status', values='n',
                                   title='Paid vs denied claims'), use_container_width=True)
            cat = d[d.denial_status == 'DENIED'].groupby('denial_category', as_index=False).n.sum() \
                .sort_values('n', ascending=False)
            st.plotly_chart(px.bar(cat, x='denial_category', y='n', title='Denial categories'),
                            use_container_width=True)
            mo = d.groupby('month', as_index=False).n.sum()
            st.plotly_chart(px.line(mo, x='month', y='n', title='Claims per month'),
                            use_container_width=True)
            top = d.groupby('carrier_name', as_index=False).n.sum().nlargest(15, 'n')
            st.plotly_chart(px.bar(top, x='n', y='carrier_name', orientation='h',
                                   title='Top payers by claim count'), use_container_width=True)
            _export(cat, f"denial_categories_{cid}")


def _cfg_label(c):
    try:
        c = json.loads(c)
        return f"mu={c.get('mu')}, eps={c.get('dp_epsilon')}"
    except Exception:
        return ""
