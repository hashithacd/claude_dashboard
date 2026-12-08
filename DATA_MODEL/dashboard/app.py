"""SGH OCR analytics dashboard. Run: streamlit run dashboard/app.py
Reads local Parquet only (analysis/data). Refresh data with the ETL, not from this app."""
import datetime as dt

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from lib import (DATA, C_NEUTRAL, C_NOCODE, C_OK, C_WRONG, MIN_COMBO_VISITS, chart_height, load, manifest, refresh_status, start_refresh,  # noqa: F401
                 rollup, scroll_height, success_chart)

st.set_page_config(page_title="SGH OCR Analytics", layout="wide")

# Screen adaptation: read the browser viewport height once and keep it in the URL (?vh=NNN, rounded to 50 px).
# Charts are then sized to fit the screen; override manually by editing the URL, e.g. http://localhost:8501/?vh=720
if "vh" not in st.query_params:
    _VH_SCRIPT = """<script>try{const p=window.parent;const h=Math.round(p.innerHeight/50)*50;
    const u=new URL(p.location.href);u.searchParams.set('vh',h);p.location.replace(u.toString());}catch(e){}</script>"""
    try:
        if hasattr(st, "iframe"):  # current API (st.components.v1.html is deprecated and logs a warning per rerun)
            st.iframe(_VH_SCRIPT, height=0)
        else:  # older Streamlit without st.iframe
            import streamlit.components.v1 as components
            components.html(_VH_SCRIPT, height=0)
    except Exception:
        pass  # use ?vh=NNN manually, or the default viewport height
CHART_H = chart_height(st.query_params.get("vh"))

# compact landing: clear Streamlit's fixed top bar (~60 px), smaller title/metrics, so KPIs + charts fit the screen
st.markdown("""
<style>
.block-container {padding-top: 3.6rem; padding-bottom: 0.3rem; padding-left: 1.2rem; padding-right: 1.2rem;}
h1 {font-size: 1.25rem !important; line-height: 1.6 !important; padding: 0 0 0.5rem 0 !important; margin: 0 !important;}
h3 {font-size: 1.05rem !important; padding: 0.5rem 0 0.5rem 0 !important; margin: 0 !important;}
[data-testid="stMetricValue"] {font-size: 1.25rem;}
[data-testid="stMetricLabel"] p {font-size: 0.75rem;}
[data-testid="stMetric"] {padding: 0;}
div[data-testid="stVerticalBlock"] {gap: 0.35rem;}
[data-testid="stWidgetLabel"] p {font-size: 0.75rem; margin-bottom: 0;}
[data-testid="stCaptionContainer"] {font-size: 0.72rem;}
button[data-baseweb="tab"] {padding-top: 0.3rem; padding-bottom: 0.3rem; height: auto; min-height: 2.2rem;}
[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {padding-top: 2.8rem;}
div[data-testid="stMarkdownContainer"] p {margin-bottom: 0.2rem;}
</style>
""", unsafe_allow_html=True)

EXEC, LLM = "daily_conversion_summary", "llm_reason_code_success_daily"
VV, KV = "validated_visits_daily", "kpi_visits_daily"
BO = "batch_outcomes_daily"
ED = "llm_edit_funnel"
BATCH_FIELDS_FROM = "2026-09-01"  # page_visits.current_batch_id is only reliably populated from here (measured 2026-10-19)
man = manifest()


def pct(n, d):
    return f"{100 * n / d:.1f}%" if d else "n/a"


def freshness(name):
    m = man.get(name, {})
    return f"Data {m.get('date_min', '?')} → {m.get('date_max', '?')} · refreshed {m.get('last_run', '?').replace('T', ' ')}"


BATCH_PAGES = ("AI reason code success", "KPI funnel", "Auto batch outcomes")
PERIODS = ["Last 7 days", "Last 30 days", "Last 3 months", "All data"]


def period_window(preset, today):
    """(from, to) dates for a preset, calendar-based on today; None = no date restriction."""
    if preset == "Last 7 days":
        return today - dt.timedelta(days=6), today
    if preset == "Last 30 days":
        return today - dt.timedelta(days=29), today
    if preset == "Last 3 months":
        return (pd.Timestamp(today) - pd.DateOffset(months=3)).date(), today
    return None


def apply_global(df, col):
    """Apply the global client + date filters (set once in the side panel) to a dataset."""
    df = df[df["license_key"].isin(G_CLIENTS)]
    if G_WINDOW:
        df = df[(df[col] >= pd.Timestamp(G_WINDOW[0])) & (df[col] <= pd.Timestamp(G_WINDOW[1]))]
    return df


def excl_no_code(df):
    """Global toggle: drop visits where the AI gave no code from the denominator (counts are additive, so this is exact)."""
    if not G_NOCODE:
        return df
    return df.assign(posted_visits=df.posted_visits - df.llm_no_code, llm_no_code=0)


def basis_col():
    return "converted_date" if G_BASIS == "Converted date" else "deposit_date"


def by_basis(df):
    """Posted-visit / KPI data on the global Date basis. Batch fields exist only for visits converted from BATCH_FIELDS_FROM
    (page_visits.current_batch_id is empty before, KPI funnel rule), so that clamp is always on the converted date."""
    df = df.assign(deposit_date=pd.to_datetime(df["deposit_date"], errors="coerce"))
    df = df[df["converted_date"] >= pd.Timestamp(BATCH_FIELDS_FROM)]
    return apply_global(df.dropna(subset=[basis_col()]), basis_col())


def compact_table(frame, first_col, first_name, height=220):
    """All rows in the given (success-rate) order, numbered so the top-to-bottom order is explicit."""
    cols = {first_col: first_name, "posted_visits": "posted visits", "llm_success": "AI success",
            "success_rate_pct": "success %", "llm_no_code": "no code", "llm_different_code": "different code"}
    out = frame[list(cols)].rename(columns=cols).reset_index(drop=True)
    out.insert(0, "#", out.index + 1)
    st.dataframe(out, hide_index=True, width="stretch", height=height,
                 column_config={"success %": st.column_config.ProgressColumn(format="%.1f%%", min_value=0, max_value=100)})


# volume buckets over a combination's total posted visits, non-overlapping: <10, 10–99, 100–499, 500–999, 1,000+
BUCKETS = ["< 10", "10–99", "100–499", "500–999", "1,000+"]
BUCKET_EDGES = [10, 100, 500, 1000]


def bucket_of(visits):
    """Volume bucket label per combination (by its total posted visits)."""
    return pd.Series([BUCKETS[sum(v >= e for e in BUCKET_EDGES)] for v in visits], index=visits.index)


def bucket_summary(frame):
    """Combinations per volume bucket with share of all combinations (visits and success % kept for hover)."""
    g = frame.assign(bucket=bucket_of(frame.posted_visits)).groupby("bucket") \
        .agg(combinations=("bucket", "size"), visits=("posted_visits", "sum"), ok=("llm_success", "sum")) \
        .reindex(BUCKETS, fill_value=0).reset_index()
    g["pct"] = 100 * g.combinations / g.combinations.sum()
    g["success %"] = (100 * g.ok / g.visits.where(g.visits > 0)).round(1)
    return g


def bucket_chart(g, title, height):
    """Bar chart on a categorical axis (equal-width, non-overlapping bars); bars labelled count and share."""
    fig = px.bar(g, x="bucket", y="combinations", title=title, hover_data={"visits": ":,", "success %": True, "pct": ":.2f"},
                 color_discrete_sequence=[C_NEUTRAL])
    fig.update_traces(text=[f"{c:,}<br>{p:.1f}%" for c, p in zip(g.combinations, g.pct)], textposition="outside", cliponaxis=False)
    fig.update_layout(xaxis_title="posted visits per combination (click a bar to filter)", yaxis_title="combinations",
                      margin=dict(t=34, b=8, l=40, r=10), height=height, yaxis_range=[0, g.combinations.max() * 1.3 or 1])
    return fig


def clicked(key, field):
    """First clicked point's `field` ('x', 'y' or 'customdata') from a chart selection kept in session state, else None."""
    ev = st.session_state.get(key)
    pts = ev.selection.points if ev else []
    if not pts:
        return None
    v = pts[0].get(field)
    return v[0] if isinstance(v, (list, tuple)) else v


st.title("SGH OCR Analytics")

# ------------------------------------------------------------------ global filters (one set for every tab)
with st.sidebar:  # navigation + global filters (one set, shared by every page)
    page = st.radio("Page", ["Execution", "AI reason code success", "Validated visits", "KPI funnel", "Auto batch outcomes", "Definitions & data"], key="g_page",
                    label_visibility="collapsed")
    @st.fragment(run_every=5)  # polls the background ETL every 5 s; the rest of the page is not re-rendered meanwhile
    def refresh_panel():
        stt = refresh_status()
        run = stt["state"] == "running"
        if st.button("⏳ Refreshing in background…" if run else "🔄 Refresh data (re-run ETL)", key="g_refresh", disabled=run,
                     use_container_width=True,
                     help="Re-pulls the last 3 months from the database (read-only, guarded ETL) in the background. "
                          "You keep working on the data already loaded; new data appears when it finishes."):
            start_refresh()
            st.rerun(scope="fragment")
        if run:
            st.caption(f"Started {stt['started'].replace('T', ' ')}. Showing the previously loaded data until it finishes (can take several minutes).")
        elif stt["state"] in ("done", "failed"):
            if stt["state"] == "done":
                st.success(f"Data refreshed {stt['ended'].replace('T', ' ')}.")
                if st.session_state.get("_refresh_seen") != stt["started"]:  # first time we see this finish: reload the page on fresh data
                    st.session_state["_refresh_seen"] = stt["started"]
                    st.cache_data.clear()
                    st.rerun()
            else:
                st.error("ETL failed (the previous data is still shown).")
            with st.expander("ETL output"):
                st.code(stt["tail"] or "(no output)")
    refresh_panel()
    st.divider()
    src = st.radio("Source", ["HTRX", "OTHER"], horizontal=True, key="g_src")  # HTRX = schema ...-htrx; OTHER = schema sgh-ocr-correspondence
    _ds = [n + ("_other" if src == "OTHER" else "") for n in (EXEC, LLM)]
    _avail = [load(n) for n in _ds if (DATA / f"{n}.parquet").exists()]
    _vv = [load(n + ("_other" if src == "OTHER" else "")) for n in (VV,) if (DATA / f"{n}{'_other' if src == 'OTHER' else ''}.parquet").exists()]
    _clients = sorted(set().union(*[set(f["license_key"].unique()) for f in _avail + _vv])) if (_avail or _vv) else []
    preset = st.radio("Period", PERIODS, index=len(PERIODS) - 1, key="g_period")
    G_CLIENTS = st.multiselect("Clients", _clients, default=_clients, key=f"g_cli_{src}")
    G_WINDOW = period_window(preset, dt.date.today())
    G_BASIS = st.radio("Date basis", ["Converted date", "Deposit date"], horizontal=True, key="g_basis",
                       help="The KPI date the Period / Advanced window and all trends use (AI reason code success, Validated visits, "
                            "KPI funnel). Execution pages are always on the converted date.")
    st.caption(f"Execution and Validated visits use the full window. Batch-based pages (AI reason code success, KPI funnel, Auto batch outcomes) "
               f"only use visits converted from {BATCH_FIELDS_FROM}, when batch fields start to be populated.")
    G_NOCODE = st.toggle("Exclude 'AI gave no code'", value=False, key="g_nocode",
                         help="On: visits where the AI returned no code are removed from the posted visits, so success % = AI matches / "
                              "visits the AI gave a code for. Applies to the AI reason code success page and the KPI funnel's "
                              "'% of CARCs > 90%'. '% of CARCs suggested' is unaffected (it measures exactly that share).")
    with st.expander("⚙ Advanced"):  # free date range, overrides Period while ticked
        if _avail:
            lo = min(f[c].min() for f, c in zip(_avail, ("converted_date", "converted_date"))).date()
            hi = max(f[c].max() for f, c in zip(_avail, ("converted_date", "converted_date"))).date()
            use_custom = st.checkbox("Use custom date range", key="g_custom")
            rng = st.date_input("Date range", (lo, hi), min_value=lo, max_value=hi, key=f"g_range_{src}")
            if use_custom and isinstance(rng, tuple) and len(rng) == 2:
                G_WINDOW = rng
        else:
            st.caption("No data loaded for this source yet.")
WINDOW_TXT = f"{G_WINDOW[0]} → {G_WINDOW[1]}" if G_WINDOW else "all loaded data"
if page in BATCH_PAGES and G_WINDOW and pd.Timestamp(G_WINDOW[0]) < pd.Timestamp(BATCH_FIELDS_FROM):
    st.caption(f"ℹ Batch fields start {BATCH_FIELDS_FROM}; this page only counts visits converted from then, so the selected window is clamped to {BATCH_FIELDS_FROM} → {G_WINDOW[1]}.")


# ------------------------------------------------------------------ Execution
if page == "Execution":
    EXEC_DS = EXEC + ("_other" if src == "OTHER" else "")
    if not (DATA / f"{EXEC_DS}.parquet").exists():
        st.info(f"No {src} data yet. Run: python .claude/skills/data-analysis/scripts/etl.py --run {EXEC_DS}")
    else:
        d = apply_global(load(EXEC_DS), "converted_date")
        st.caption(f"{src} · filter {WINDOW_TXT} · {freshness(EXEC_DS)}")
        if d.empty:
            st.info("No data for this selection.")
        else:
            daily = rollup(d, EXEC, ["converted_date"]).sort_values("converted_date")
            tot = rollup(d, EXEC, [])
            files = int(daily.files_executed.sum())  # sum of daily counts: a file converted over 2 days counts on both
            pages = int(tot.converted_page_count.iloc[0])
            visits = int(tot.validated_visit_count.iloc[0])
            k = st.columns(4)
            k[0].metric("Files executed (sum of daily)", f"{files:,}")
            k[1].metric("Pages converted", f"{pages:,}")
            k[2].metric("Validated visits", f"{visits:,}")
            k[3].metric("Avg files / active day", f"{files / len(daily):.1f}")

            c1, c2 = st.columns(2)
            fig = px.bar(daily, x="converted_date", y="files_executed", title="Files executed per day",
                         color_discrete_sequence=[C_NEUTRAL])
            fig.update_layout(xaxis_title=None, yaxis_title="files", margin=dict(t=40, b=10), height=CHART_H)
            if G_WINDOW:  # x axis spans exactly the selected period (half-day pad so edge bars are not clipped)
                fig.update_xaxes(range=[pd.Timestamp(G_WINDOW[0]) - pd.Timedelta(hours=12), pd.Timestamp(G_WINDOW[1]) + pd.Timedelta(hours=12)])
            c1.plotly_chart(fig, width="stretch")
            by_cd = rollup(d, EXEC, ["converted_date", "license_key"]).sort_values("converted_date")
            fig = px.bar(by_cd, x="converted_date", y="converted_page_count", color="license_key",
                         title="Pages converted per day, by client")
            fig.update_layout(xaxis_title=None, yaxis_title="pages", legend_title="client", margin=dict(t=40, b=10), height=CHART_H)
            if G_WINDOW:
                fig.update_xaxes(range=[pd.Timestamp(G_WINDOW[0]) - pd.Timedelta(hours=12), pd.Timestamp(G_WINDOW[1]) + pd.Timedelta(hours=12)])
            c2.plotly_chart(fig, width="stretch")

            st.subheader("By client")
            cl = rollup(d, EXEC, ["license_key"]).sort_values("converted_page_count", ascending=False)
            cl["files_executed"] = cl.license_key.map(  # per-client file total = sum of that client's daily counts
                d.groupby("license_key").files_executed.sum())
            show = cl[["license_key", "files_executed", "converted_page_count", "validated_visit_count",
                       "validated_visits_per_100_pages", "assigned_pct", "reviewed_pct"]].rename(columns={
                "license_key": "client", "files_executed": "files", "converted_page_count": "pages",
                "validated_visit_count": "validated visits", "validated_visits_per_100_pages": "visits / 100 pages",
                "assigned_pct": "assigned %", "reviewed_pct": "reviewed %"})
            st.dataframe(show, hide_index=True, width="stretch", column_config={
                "client": st.column_config.TextColumn(alignment="center"),
                "files": st.column_config.NumberColumn(alignment="center", format="%d"),
                "pages": st.column_config.NumberColumn(alignment="center", format="%d"),
                "validated visits": st.column_config.NumberColumn(alignment="center", format="%d"),
                "visits / 100 pages": st.column_config.NumberColumn(alignment="center", format="%.1f"),
                "assigned %": st.column_config.ProgressColumn(format="%.1f", min_value=0, max_value=100),
                "reviewed %": st.column_config.ProgressColumn(format="%.1f", min_value=0, max_value=100)})
            st.caption("Latest 2–3 days are still in progress, so reviewed % is understated there.")

# ------------------------------------------------------------------ LLM
if page == "AI reason code success":
    src_l = src  # source, clients and period come from the global filters
    LLM_DS = LLM + ("_other" if src_l == "OTHER" else "")
    if not (DATA / f"{LLM_DS}.parquet").exists():  # no st.stop(): the Definitions tab must still render
        st.info(f"No {src_l} data yet. Run: python .claude/skills/data-analysis/scripts/etl.py --run {LLM_DS}")
        d = pd.DataFrame(columns=["converted_date"])
    else:
        d = excl_no_code(by_basis(load(LLM_DS)))
        st.caption(f"{src_l} · {G_BASIS.lower()}{' · AI no-code visits excluded' if G_NOCODE else ''} · filter {WINDOW_TXT} · visits converted from {BATCH_FIELDS_FROM} (KPI funnel rule) · {freshness(LLM_DS)}")
        if d.empty:
            st.info("No data for this selection.")
    if d.empty:
        pass  # message already shown above (missing dataset or empty selection)
    else:
        t = rollup(d, LLM, []).iloc[0]
        k = st.columns(4)
        k[0].metric("Posted visits", f"{int(t.posted_visits):,}")
        k[1].metric("AI success", f"{t.success_rate_pct:.1f}%")
        k[2].metric("Success (AI-proposed visits only)", f"{t.success_rate_proposed_pct:.1f}%")
        k[3].metric("Failed: AI gave no code", "excluded" if G_NOCODE else pct(t.llm_no_code, t.posted_visits))

        # ---- weekly trends side by side; both follow the single Clients filter above
        cl = rollup(d, LLM, ["license_key"]).sort_values("posted_visits", ascending=False)  # client list for the drill-down
        kc, kb, kk, kn = f"pick_client_{src_l}", f"bk_{src_l}", f"pick_car_{src_l}", f"bk_n_{src_l}"
        clients = ["All selected"] + list(cl.license_key)
        if st.session_state.get(kc) not in clients:
            st.session_state[kc] = "All selected"
        wk = d.assign(week=d[basis_col()].dt.to_period("W").dt.start_time)
        wc = wk.groupby(["week", "license_key"])[["posted_visits", "llm_success"]].sum().reset_index()
        wc["success %"] = (100 * wc.llm_success / wc.posted_visits).round(2)
        wk = wk.groupby("week")[["posted_visits", "llm_success"]].sum().reset_index()  # rate from sums below
        wk["success %"] = (100 * wk.llm_success / wk.posted_visits).round(2)
        _last = d[basis_col()].max()  # last day with data: shown in the hover, since each point is labelled with its week's Monday
        wk["covers"] = [f"{w:%d %b} → {min(w + pd.Timedelta(days=6), _last):%d %b}" for w in wk.week]
        wc["covers"] = [f"{w:%d %b} → {min(w + pd.Timedelta(days=6), _last):%d %b}" for w in wc.week]
        t1, t2 = st.columns(2)
        fig = px.line(wk, x="week", y="success %", markers=True, title="Weekly success % (point = week start, Monday; latest week partial)",
                      color_discrete_sequence=[C_OK], hover_data=["covers", "posted_visits"])
        fig.update_layout(xaxis_title=None, margin=dict(t=34, b=8, l=8, r=8), yaxis_range=[0, 100], height=CHART_H)
        t1.plotly_chart(fig, width="stretch")
        fig = px.line(wc, x="week", y="success %", color="license_key", markers=True, custom_data=["license_key"],
                      title="Weekly success % by client (point = week start; click to drill into a client)",
                      hover_data=["covers", "posted_visits"])
        fig.update_layout(xaxis_title=None, legend_title="client", margin=dict(t=34, b=8, l=8, r=8), yaxis_range=[0, 100],
                          height=CHART_H, legend=dict(orientation="h", y=-0.15))
        tr_key = f"tr_client_{src_l}_{st.session_state[kc]}"  # key follows the picked client => old highlight is cleared

        def _pick_client(ck=tr_key):
            c = clicked(ck, "customdata")
            if c:
                st.session_state[kc] = c
        t2.plotly_chart(fig, width="stretch", on_select=_pick_client, selection_mode="points", key=tr_key)

        @st.fragment  # widgets inside rerun only this section (no full-page refresh)
        def drill_down():
            # ---- drill-down
            st.subheader("Drill-down: client → carrier → true reason code")
            st.caption("Click a client point in the trend, a bucket point, or a bar to filter everything below. "
                       "Click the same bucket again, or ↺ Reset, to clear.")
            s1, s2, s3, s4, s5, s6 = st.columns([2, 2, 2, 2, 2, 1])
            pick_client = s1.selectbox("Client", clients, key=kc)
            dd = d if pick_client == "All selected" else d[d.license_key == pick_client]
            show_all = s3.toggle("🔍 Show all combinations", value=False,
                                 help=f"Off (default): only combinations with more than {MIN_COMBO_VISITS} posted visits, "
                                      "because rates on tiny samples are misleading. On: every combination.")
            by_reason = s5.radio("Drill order", ["Carrier → reason code", "Reason code → carrier"],
                                 help="Choose which dimension is listed first. The picked item filters the other one.")                 == "Reason code → carrier"
            P, S = ("reason_code", "carrier_code") if by_reason else ("carrier_code", "reason_code")
            PL, SL = ("true reason code", "carrier") if by_reason else ("carrier", "true reason code")
            low_first = s4.radio("Sort by success %", ["High → low", "Low → high"], horizontal=True) == "Low → high"

            def _reset():
                st.session_state[kc], st.session_state[kk], st.session_state[kb] = "All selected", "—", None
                st.session_state[kn] = st.session_state.get(kn, 0) + 1  # new chart key = selection highlight cleared
            s6.button("↺ Reset", on_click=_reset)

            def prep(frame):
                """Apply the >MIN_COMBO_VISITS rule (unless switched off) and sort by success rate."""
                total = len(frame)
                if not show_all:
                    frame = frame[frame.posted_visits > MIN_COMBO_VISITS]
                frame = frame.sort_values(["success_rate_pct", "posted_visits"], ascending=[low_first, False])
                return frame, total

            rule = "all combinations" if show_all else f"> {MIN_COMBO_VISITS} posted visits"
            # one summary: carrier x reason-code combinations per posted-visit volume bucket; clicking a bucket filters the lists
            cr = rollup(dd, LLM, ["carrier_code", "reason_code"])  # all combinations, not limited by the display rule
            bk_key = f"bk_chart_{src_l}_{st.session_state.get(kn, 0)}"

            def _pick_bucket(ck=bk_key):
                st.session_state[kb] = clicked(ck, "x")
            if cr.empty:
                st.info("No combinations for this selection.")
            else:
                g = bucket_summary(cr)
                n_all = int(g.combinations.sum())
                st.markdown(f"**Distribution of combinations by posted visits** · **{n_all:,}** combinations · "
                            f"**{100 * g.combinations.iloc[0] / n_all:.1f}%** under 10 visits · "
                            f"**{100 * g.combinations.iloc[2:].sum() / n_all:.1f}%** with 100+ visits (all combinations, any volume)")
                SUM_H = 250
                b1, b2 = st.columns([3, 2])
                b1.plotly_chart(bucket_chart(g, "", SUM_H), width="stretch", on_select=_pick_bucket,
                                selection_mode="points", key=bk_key)
                tbl = pd.DataFrame({"Posted visits per combination": g.bucket, "Combinations": g.combinations,
                                    "Percentage": g.pct.round(2)})
                tbl.loc[len(tbl)] = ["Total", n_all, 100.0]
                b2.dataframe(tbl, hide_index=True, width="stretch", height=SUM_H,
                             column_config={"Combinations": st.column_config.NumberColumn(format="%d"),
                                            "Percentage": st.column_config.NumberColumn(format="%.2f%%")})
            bk = st.session_state.get(kb)
            cr_b = cr[bucket_of(cr.posted_visits) == bk] if bk and not cr.empty else cr.iloc[0:0]
            if bk and cr_b.empty:
                bk = None  # clicked bucket has no combinations under the current filters

            car_all = rollup(dd, LLM, [P])
            car, car_total = prep(car_all)
            if bk:  # keep items that have at least one combination in the clicked bucket
                car = car[car[P].isin(cr_b[P])]
            opts = ["—"] + list(car_all[car_all[P].isin(car[P])]
                                .sort_values("posted_visits", ascending=False)[P])
            if st.session_state.get(kk) not in opts:
                st.session_state[kk] = "—"
            pick_car = s2.selectbox(f"{PL.capitalize()} (for {SL}s)", opts, key=kk)
            flt = f" · bucket **{bk}** ({PL}s with at least one combination in it)" if bk else ""
            # reason codes of the picked carrier (computed first: the right column shows chart + data grid)
            rc = rc_total = None
            if pick_car != "—":
                rc_all = rollup(dd[dd[P] == pick_car], LLM, [S])
                if bk:
                    rc_all = rc_all[rc_all[S].isin(cr_b[cr_b[P] == pick_car][S])]
                rc, rc_total = prep(rc_all)

            # left = carriers (15 bars visible); right = two rows (reason-code chart, data grid) with the same total height
            BOX_H = scroll_height()
            RC_H = 250                      # right, row 1
            GRID_H = BOX_H - RC_H - 8       # right, row 2 (8 px = gap between the two stacked boxes)
            left, right = st.columns(2)
            with left:
                st.markdown(f"**{PL.capitalize()}s** · {len(car)} of {car_total} shown ({rule}){flt}")
                if car.empty:
                    st.info(f"No {PL} above the threshold. Switch on 'Show all combinations'.")
                else:
                    car_key = f"car_chart_{src_l}_{P}"  # stable key: the scroll box is not rebuilt when another carrier is picked

                    def _pick_car(ck=car_key):
                        c = clicked(ck, "y")
                        if c:
                            st.session_state[kk] = c
                    with st.container(height=BOX_H):
                        st.plotly_chart(success_chart(car, P, f"Success % by {PL} (click a bar)",
                                                    selected=None if pick_car == "—" else pick_car), width="stretch",
                                        on_select=_pick_car, selection_mode="points", key=car_key)
                    if by_reason and car[P].astype(str).str.contains(",").any():
                        st.caption("Multi-code truths (e.g. CO16,CO234) count as a success when the AI matches any one of the codes; order is ignored.")
            with right:
                if rc is None:
                    st.markdown(f"**{SL.capitalize()}s**")
                else:
                    st.markdown(f"**{SL.capitalize()}s for {pick_car}** · {len(rc)} of {rc_total} shown ({rule})"
                                + (f" · bucket {bk}" if bk else ""))
                with st.container(height=RC_H):
                    if rc is None:
                        st.info(f"Click a bar (or pick a {PL}) to see the {SL}s behind it. "
                                + ("Success % is the AI's recall for each true reason code." if not by_reason else
                                   "Success % is the AI's recall for the picked true reason code per carrier."))
                    elif rc.empty:
                        st.info(f"No {SL} above the threshold for this selection. Switch on 'Show all combinations'.")
                    else:
                        st.plotly_chart(success_chart(rc, S, f"AI success % per {SL}"), width="stretch")
                        if "reason_code" in rc and rc["reason_code"].astype(str).str.contains(",").any():
                            st.caption("Multi-code truths (e.g. CO16,CO234) count as a success when the AI matches any one of the codes; order is ignored.")
                with st.container(height=GRID_H):  # data grid: switch between the carrier and the reason-code table
                    g_car, g_rc = st.tabs([f"{PL.capitalize()}s", f"{SL.capitalize()}s"])
                    with g_car:
                        if car.empty:
                            st.caption("No carriers to list.")
                        else:
                            compact_table(car, P, PL, height=GRID_H - 70)
                    with g_rc:
                        if rc is None or rc.empty:
                            st.caption(f"Pick a {PL} to list its {SL}s.")
                        else:
                            compact_table(rc, S, SL, height=GRID_H - 70)

        drill_down()

# ------------------------------------------------------------------ Validated visits
if page == "Validated visits":
    VV_DS = VV + ("_other" if src == "OTHER" else "")
    if not (DATA / f"{VV_DS}.parquet").exists():
        st.info(f"No {src} data yet. Run: python .claude/skills/data-analysis/scripts/etl.py --run {VV_DS}")
    else:
        basis = "converted_date" if G_BASIS == "Converted date" else "deposit_date"
        d = load(VV_DS).copy()
        d["deposit_date"] = pd.to_datetime(d["deposit_date"], errors="coerce")
        no_dep = int(d.loc[d.deposit_date.isna(), "validated_visits"].sum())
        d = apply_global(d.dropna(subset=[basis]), basis)
        st.caption(f"{src} · {G_BASIS.lower()} · filter {WINDOW_TXT} · {freshness(VV_DS)}")
        if d.empty:
            st.info("No data for this selection.")
        else:
            total = int(d.validated_visits.sum())
            in_batch = int(d.loc[d.batch_status == "In batch", "validated_visits"].sum())
            k = st.columns(5)
            k[0].metric("Validated visits", f"{total:,}")
            k[1].metric("In a batch", f"{in_batch:,}", f"{in_batch / total:.1%}", delta_color="off")
            k[2].metric("Not in a batch", f"{total - in_batch:,}", f"{(total - in_batch) / total:.1%}", delta_color="off")
            k[3].metric("Avg / active day", f"{total / d[basis].nunique():,.1f}")
            k[4].metric("Clients", f"{d.license_key.nunique():,}")
            bsel = st.radio("Batch", ["All", "In batch", "Not in batch"], horizontal=True, key="g_vv_batch")
            if bsel != "All":
                d = d[d.batch_status == bsel]
            daily = d.groupby(basis, as_index=False)["validated_visits"].sum().sort_values(basis)
            grp = st.radio("Group by", ["Validation type", "Batch status", "Client", "None"], horizontal=True, key="g_vv_group")
            gcol = {"Validation type": "validation_type", "Batch status": "batch_status", "Client": "license_key"}.get(grp)
            if gcol:
                cd = d.groupby([basis, gcol], as_index=False)["validated_visits"].sum()
                fig = px.bar(cd, x=basis, y="validated_visits", color=gcol,
                             labels={basis: G_BASIS, "validated_visits": "validated visits",
                                     "validation_type": "validation type", "license_key": "client"})
            else:
                fig = px.bar(daily, x=basis, y="validated_visits", color_discrete_sequence=[C_NEUTRAL],
                             labels={basis: G_BASIS, "validated_visits": "validated visits"})
            fig.update_layout(height=CHART_H, margin=dict(l=0, r=0, t=10, b=0))
            st.plotly_chart(fig, use_container_width=True)
            with st.expander("Daily table"):
                pv = d.pivot_table(index=basis, columns="validation_type", values="validated_visits",
                                   aggfunc="sum", fill_value=0)
                pv.insert(0, "total", pv.sum(axis=1))
                pv.index = pv.index.date
                pv.index.name = G_BASIS.lower()
                st.dataframe(pv.sort_index(), use_container_width=True)
            if basis == "converted_date" and no_dep:
                st.caption(f"{no_dep:,} validated visits in the loaded window have no deposit date.")


# ------------------------------------------------------------------ KPI funnel
# Rules: .claude/skills/kpi-funnel/SKILL.md (visit status, LLM confirmation, batch and posting type come from ocr_mf_page_visits)
if page == "KPI funnel":
    sfx = "_other" if src == "OTHER" else ""
    need = [n + sfx for n in (EXEC, KV, LLM)]
    miss = [n for n in need if not (DATA / f"{n}.parquet").exists()]
    if miss:
        st.info(f"Missing {src} datasets: {', '.join(miss)}. Run: python .claude/skills/data-analysis/scripts/etl.py --run-all")
    else:
        ex = apply_global(load(EXEC + sfx), "converted_date")
        ex = ex[ex.converted_date >= pd.Timestamp(BATCH_FIELDS_FROM)]  # same visits as the batch KPIs below
        kv = by_basis(load(KV + sfx))  # batch fields are only populated from BATCH_FIELDS_FROM (converted date)
        lm = by_basis(load(LLM + sfx))
        st.caption(f"{src} · filter {WINDOW_TXT} · pages always on converted date, other KPIs on {G_BASIS.lower()} · "
                   f"batch-based KPIs from {BATCH_FIELDS_FROM} (page_visits.current_batch_id is empty before)")

        pages = int(ex.converted_page_count.sum())
        ib = kv[kv.posting_type != "NOT IN BATCH"]  # in batch = page_visits.current_batch_id not null
        n_ib = int(ib.validated_visits.sum())
        llm_ib = int(ib.loc[ib.llm_confirmed == "Yes", "validated_visits"].sum())
        man_ib = int(ib.loc[(ib.validation_type == "MANUAL") & (ib.llm_confirmed == "No"), "validated_visits"].sum())
        pb = ib[ib.batch_status == "POSTED"]  # only visits of POSTED batches are posted (AUTO batches wait in PENDING_APPROVAL)
        n_pb = int(pb.validated_visits.sum())
        auto = int(pb.loc[pb.posting_type == "AUTO", "validated_visits"].sum())
        manual = int(pb.loc[pb.posting_type == "MANUAL", "validated_visits"].sum())
        auto_pend = int(ib.loc[(ib.posting_type == "AUTO") & (ib.batch_status == "PENDING_APPROVAL"), "validated_visits"].sum())
        posted = int(lm.posted_visits.sum())
        suggested = posted - int(lm.llm_no_code.sum())
        combo = rollup(excl_no_code(lm), LLM, ["carrier_code", "reason_code"])
        combo = combo[combo.posted_visits > MIN_COMBO_VISITS]
        n_hi = int((combo.success_rate_pct > 90).sum())

        def pct(a, b):
            return f"{a / b:.1%}" if b else "n/a"

        r1 = st.columns(3)
        r1[0].metric("# pages sent to SGH", f"{pages:,}")
        r1[1].metric("Visit validation % (LLM)", pct(llm_ib, n_ib),
                     help="Actually LLM validated (llm_validation_confirmation = 1 and llm_validated_visit = visit_number) / "
                          f"validated visits in a batch. LLM / (LLM + MANUAL) = {pct(llm_ib, llm_ib + man_ib)}")
        r1[2].metric("% of CARCs suggested", pct(suggested, posted), help="Posted visits where the AI returned a reason code / posted visits")
        r2 = st.columns(3)
        r2[0].metric("% of CARCs > 90% accuracy", pct(n_hi, len(combo)),
                     delta=f"{n_hi:,} of {len(combo):,} CARCs", delta_color="off", delta_arrow="off",
                     help=f"{n_hi:,} of {len(combo):,} carrier x reason-code combinations (more than {MIN_COMBO_VISITS} posted visits) with AI success above 90%")
        r2[1].metric("Auto posted / total posted", pct(auto, n_pb), delta=f"{auto:,} of {n_pb:,} posted visits", delta_color="off", delta_arrow="off",
                     help="Visits in POSTED batches with batch_type = AUTO / visits in POSTED batches. AUTO visits in PENDING_APPROVAL batches are not posted and excluded.")
        r2[2].metric("Manually posted / total posted", pct(manual, n_pb), delta=f"{manual:,} of {n_pb:,} posted visits", delta_color="off", delta_arrow="off",
                     help="Visits in POSTED batches with batch_type not AUTO / visits in POSTED batches")
        r3 = st.columns(3)
        r3[0].metric("Auto pending approval (not posted)", f"{auto_pend:,}",
                     delta=f"{pct(auto_pend, auto + auto_pend)} of auto visits", delta_color="off", delta_arrow="off",
                     help="AUTO batch visits waiting in PENDING_APPROVAL (audit). Only approved batches are posted. Shown for visibility; not in the posted KPIs.")

        stages = pd.DataFrame({
            "stage": ["Validated visits in a batch", "LLM validated (confirmed)", "Posted visits (POSTED batches)",
                      "CARC suggested by AI", "Auto posted", "Auto pending approval", "Manually posted"],
            "count": [n_ib, llm_ib, posted, suggested, auto, auto_pend, manual]})
        fig = px.bar(stages, x="count", y="stage", orientation="h", text="count", color_discrete_sequence=[C_NEUTRAL])
        fig.update_yaxes(autorange="reversed", title=None)
        fig.update_traces(texttemplate="%{text:,}")
        fig.update_layout(height=max(300, CHART_H), margin=dict(l=0, r=0, t=10, b=0), xaxis_title=None)
        st.plotly_chart(fig, use_container_width=True)

        # daily auto posted vs total posted (same rule as the tiles: visits in POSTED batches; AUTO = batch_type AUTO)
        bc = basis_col()
        pv = pb.validated_visits
        pend = ib[(ib.posting_type == "AUTO") & ib.batch_status.isin(["PENDING_APPROVAL", "PENDING_POSTING"])]
        dly = (pb.assign(auto_posted=pv.where(pb.posting_type == "AUTO", 0), total_posted=pv)
                 .groupby(bc)[["auto_posted", "total_posted"]].sum()
                 .join(pend.groupby(bc).validated_visits.sum().rename("auto_pending"), how="outer").fillna(0)
                 .reset_index().sort_values(bc))
        if not dly.empty:
            dly["auto_share_pct"] = (100 * dly.auto_posted / dly.total_posted.where(dly.total_posted > 0)).round(1)
            st.markdown(f"**Auto posted vs total posted per day** · by {G_BASIS.lower()}")
            fd = go.Figure()
            fd.add_bar(x=dly[bc], y=dly.total_posted, name="Total posted", marker_color=C_NEUTRAL,
                       hovertemplate="%{x|%a %d %b}: %{y:,}<extra></extra>")
            fd.add_bar(x=dly[bc], y=dly.auto_posted, name="Auto posted", marker_color=C_OK,
                       hovertemplate="%{x|%a %d %b}: %{y:,}<extra></extra>")
            fd.add_scatter(x=dly[bc], y=dly.auto_pending, name="Auto pending (approval / posting)", mode="lines+markers",
                           line=dict(color=C_NOCODE, dash="dot"), hovertemplate="%{y:,}<extra></extra>")
            fd.add_scatter(x=dly[bc], y=dly.auto_share_pct, name="Auto posted % of total posted", yaxis="y2", mode="lines+markers",
                           line=dict(color=C_WRONG), hovertemplate="%{y:.1f}%<extra></extra>")
            fd.update_layout(height=280, margin=dict(l=0, r=0, t=10, b=0), hovermode="x unified", barmode="overlay",
                             yaxis=dict(title="visits"), yaxis2=dict(title="Auto %", overlaying="y", side="right", rangemode="tozero"),
                             legend=dict(orientation="h", y=1.15))
            st.plotly_chart(fd, use_container_width=True)
            st.caption("Posted = visits in POSTED batches. The newest days are still filling: batching and posting lag the converted date.")

        with st.expander("KPI definitions and caveats"):
            st.markdown(
                "- **Visit status** (validated, type, LLM confirmation, batch, batch type) comes from `ocr_mf_page_visits`; "
                "counts are validated rows of `ocr_mf_transaction_summary`.\n"
                "- **In a batch** = `page_visits.current_batch_id` not null. **Posted** = in a batch whose `current_batch_status` is POSTED. "
                "**Auto posted** = posted and `batch_type = 'AUTO'`, otherwise manual. AUTO visits in PENDING_APPROVAL batches are shown "
                "separately and are not posted.\n"
                f"- **Batch-based KPIs** (visit validation %, auto and manual posted) only use visits converted from {BATCH_FIELDS_FROM}: "
                "`current_batch_id` is empty for earlier visits.\n"
                "- **% of CARCs suggested / > 90%** and the **AI reason code success** page use the same rule as above (`llm_reason_code_success_daily`: "
                "`page_visits.current_batch_id` not null, batch POSTED, from "
                f"{BATCH_FIELDS_FROM}); all batch-based KPIs use the global Date basis (converted or deposit date).\\n"
                "- Accuracy is measured per carrier x reason-code combination because no per-prediction confidence is stored.\n"
                "- Stages use different date axes (converted vs posted date) and populations, so counts are not one cohort.")


# ------------------------------------------------------------------ Auto batch outcomes
POSTED_ROWS = ("PROCESSED", "MANUALLY POSTED")


def reason_category(s):
    """Group the free-text rejection comment into a few business categories (keyword rules, first match wins)."""
    x = " ".join(str(s).lower().split())
    if x in ("", "(no comment)"):
        return "No comment"
    if "test" in x:
        return "Testing file"
    if any(k in x for k in ("already", "duplicate", "posted by", "posted under", "posted to", "worked through")):
        return "Already posted / duplicate"
    if "claim" in x:
        return "Claim number error"
    if "remark" in x:
        return "Remark code issue"
    if any(k in x for k in ("reason code", "denial code", "incorrect code", "wrong code", "carc")):
        return "Reason / denial code issue"
    if any(k in x for k in ("escalat", "missing", "mrr", "appeal", "need to", "cpt", "info", "payment", "eob")):
        return "Missing info / escalation"
    return "Other"


def bo_count(frame, **cond):
    """Sum of batch_rows after equality / membership filters."""
    for c, v in cond.items():
        frame = frame[frame[c].isin(v) if isinstance(v, (list, tuple, set)) else frame[c] == v]
    return int(frame.batch_rows.sum())


def bo_pct(a, b):
    return f"{a / b:.1%}" if b else "n/a"


if page == "Auto batch outcomes":
    BO_DS = BO + ("_other" if src == "OTHER" else "")
    KV_DS = KV + ("_other" if src == "OTHER" else "")
    if not (DATA / f"{BO_DS}.parquet").exists():
        st.info(f"No {src} data yet. Run: python .claude/skills/data-analysis/scripts/etl.py --run {BO_DS}")
    else:
        bo = by_basis(load(BO_DS))
        st.caption(f"{src} · {G_BASIS.lower()} · filter {WINDOW_TXT} · visits converted from {BATCH_FIELDS_FROM} · {freshness(BO_DS)}")
        au = bo[bo.batch_type == "AUTO"]
        # rejected = batch row REJECTED, or the visit is currently REJECTED in the transaction summary (its batch row can still say PENDING_POSTING)
        au = au.assign(outcome=au.row_status.where(au.ts_status != "REJECTED", "REJECTED"))
        if au.empty:
            st.info("No AUTO batch rows for this selection.")
        else:
            a_all = int(au.batch_rows.sum())
            a_post = bo_count(au, outcome=list(POSTED_ROWS))
            a_pend = bo_count(au, outcome="PENDING_POSTING")
            a_rej = bo_count(au, outcome="REJECTED")
            rj = au[au.outcome == "REJECTED"]
            k = st.columns(4)
            k[0].metric("Visits in AUTO batches", f"{a_all:,}")
            k[1].metric("Posted", f"{a_post:,}", bo_pct(a_post, a_all), delta_color="off")
            k[2].metric("Still pending", f"{a_pend:,}", bo_pct(a_pend, a_all), delta_color="off",
                        help="PENDING_POSTING rows not rejected: waiting for approval or posting, or left behind in an already posted batch.")
            k[3].metric("Rejected", f"{a_rej:,}", bo_pct(a_rej, a_all), delta_color="off",
                        help="Batch row REJECTED, plus visits currently REJECTED in the transaction summary whose batch row is still PENDING_POSTING. "
                             "The rejection comment is only kept while a visit is rejected; it is cleared when the visit is reposted.")

            # ---- weekly outcome mix of AUTO batch rows
            w = au.assign(week=au[basis_col()].dt.to_period("W").dt.start_time)
            w = w.groupby(["week", "outcome"], as_index=False).batch_rows.sum()
            fig = px.bar(w, x="week", y="batch_rows", color="outcome", title="AUTO batch visits per week by outcome",
                         labels={"batch_rows": "visits", "week": ""})
            fig.update_layout(height=CHART_H, margin=dict(l=0, r=0, t=34, b=0), legend=dict(orientation="h", y=-0.15))
            st.plotly_chart(fig, use_container_width=True)

            # ---- what happened to the rejected visits
            st.subheader("What happened to the rejected AUTO visits")
            if rj.empty:
                st.info("No rejected AUTO visits for this selection.")
            else:
                rj = rj.assign(edit=rj.edited_after_reject.map({1.0: "edited after rejection", 0.0: "no edit recorded"}).fillna("unknown"))
                f = rj.groupby(["fate", "edit"], as_index=False).batch_rows.sum()
                c1, c2 = st.columns([3, 2])
                fig = px.bar(f, x="batch_rows", y="fate", color="edit", orientation="h", text="batch_rows",
                             title="Fate of rejected AUTO visits", labels={"batch_rows": "visits", "fate": ""})
                fig.update_traces(texttemplate="%{text:,}")
                fig.update_layout(height=260, margin=dict(l=0, r=0, t=34, b=0), legend=dict(orientation="h", y=-0.3))
                c1.plotly_chart(fig, use_container_width=True)
                ft = f.pivot_table(index="fate", columns="edit", values="batch_rows", aggfunc="sum", fill_value=0)
                ft["total"] = ft.sum(axis=1)
                ft["share %"] = (100 * ft.total / ft.total.sum()).round(1)
                c2.dataframe(ft, use_container_width=True)
                rep_all = bo_count(rj, fate="posted in another batch")
                rep_same = bo_count(rj, fate="posted in another batch", edited_after_reject=0.0)
                st.caption(f"{rep_all:,} of {a_rej:,} rejected visits ({bo_pct(rep_all, a_rej)}) were posted in another batch; "
                           f"{rep_same:,} of them ({bo_pct(rep_same, rep_all)}) have no recorded edit after the rejection, i.e. they were reposted with the "
                           "information they had in the AUTO batch (inferred from visit_audit_history_log, which starts 2026-09-04; "
                           "only the existence of an edit is tested, not what changed).")

                # ---- rejection reasons
                st.subheader("Rejection reasons")
                scope = st.radio("Rejected visits", ["All", "Posted in another batch", "Not re-posted"], horizontal=True, key="bo_scope")
                if scope == "Posted in another batch":
                    rr = rj[rj.fate == "posted in another batch"]
                elif scope == "Not re-posted":
                    rr = rj[rj.fate != "posted in another batch"]
                else:
                    rr = rj
                rr = rr.assign(category=rr.rejection_reason.map(reason_category),
                               reason=rr.rejection_reason.map(lambda s: " ".join(str(s).lower().split()) or "(no comment)"))
                cat = rr.groupby("category", as_index=False).batch_rows.sum().sort_values("batch_rows", ascending=False)
                top = rr.groupby("reason", as_index=False).batch_rows.sum().sort_values("batch_rows", ascending=False)
                r1, r2 = st.columns(2)
                fig = px.bar(cat, x="batch_rows", y="category", orientation="h", text="batch_rows", color_discrete_sequence=[C_NEUTRAL],
                             title=f"By category ({int(cat.batch_rows.sum()):,} visits)", labels={"batch_rows": "visits", "category": ""})
                fig.update_yaxes(autorange="reversed")
                fig.update_traces(texttemplate="%{text:,}")
                fig.update_layout(height=320, margin=dict(l=0, r=0, t=34, b=0))
                r1.plotly_chart(fig, use_container_width=True)
                top = top.assign(share=(100 * top.batch_rows / top.batch_rows.sum()).round(1)).rename(
                    columns={"batch_rows": "visits", "share": "share %"})
                r2.markdown(f"**Comments (top 15 of {len(top):,})**")
                r2.dataframe(top.head(15), hide_index=True, use_container_width=True, height=280)
                with st.expander("All comments"):
                    st.dataframe(top, hide_index=True, use_container_width=True)

            # ---- posting %: as is vs if unchanged reposts had stayed auto
            st.subheader("Auto posting %: as is, and what it would be")
            posted_all = bo_count(bo, row_status=list(POSTED_ROWS))
            repost_all = bo_count(rj, fate="posted in another batch") if not rj.empty else 0
            repost_same = bo_count(rj, fate="posted in another batch", edited_after_reject=0.0) if not rj.empty else 0
            tag = None
            if (DATA / f"{KV_DS}.parquet").exists():
                kv_ = by_basis(load(KV_DS))
                pbv = kv_[(kv_.posting_type != "NOT IN BATCH") & (kv_.batch_status == "POSTED")]
                tag = (int(pbv.loc[pbv.posting_type == "AUTO", "validated_visits"].sum()), int(pbv.validated_visits.sum()))
            p = st.columns(4)
            p[0].metric("Funnel (visit tagged AUTO)", bo_pct(*tag) if tag else "n/a",
                        help="Today's KPI funnel definition: page_visits.batch_type = 'AUTO' / posted visits.")
            p[1].metric("Auto posted, by batch", bo_pct(a_post, posted_all), delta=f"{a_post:,} of {posted_all:,} posted visits",
                        delta_color="off", delta_arrow="off",
                        help="Visits posted from AUTO batches / all posted visits (batch type of the batch the visit was posted from).")
            p[2].metric("If unchanged reposts had stayed auto", bo_pct(a_post + repost_same, posted_all),
                        delta=f"+{repost_same:,} visits", delta_color="off", delta_arrow="off",
                        help="Adds rejected AUTO visits later posted in another batch with no recorded edit: the AUTO decision was right, "
                             "the rejection only moved them to a manual batch.")
            p[3].metric("Ceiling: all reposted rejects", bo_pct(a_post + repost_all, posted_all),
                        delta=f"+{repost_all:,} visits", delta_color="off", delta_arrow="off",
                        help="Upper bound: every rejected AUTO visit that was later posted, even if it was edited.")
            st.caption("Posted visits = visits posted from batch rows in the selection (AUTO plus standard batches). A reposted visit is counted "
                       "once, in the batch it was posted from. Rows still pending are not posted yet and are excluded.")

            # ---- weekly trend of the same three auto posting %
            wk = bo.assign(week=bo[basis_col()].dt.to_period("W").dt.start_time)
            wk = wk.assign(
                posted=wk.batch_rows.where(wk.row_status.isin(POSTED_ROWS), 0),
                auto_posted=wk.batch_rows.where((wk.batch_type == "AUTO") & wk.row_status.isin(POSTED_ROWS), 0),
                same=wk.batch_rows.where((wk.batch_type == "AUTO") & (wk.fate == "posted in another batch") & (wk.edited_after_reject == 0), 0),
                allre=wk.batch_rows.where((wk.batch_type == "AUTO") & (wk.fate == "posted in another batch"), 0))
            wk = wk.groupby("week", as_index=False)[["posted", "auto_posted", "same", "allre"]].sum()
            wk = wk[wk.posted > 0]
            wk["Auto posted, by batch"] = 100 * wk.auto_posted / wk.posted
            wk["If unchanged reposts had stayed auto"] = 100 * (wk.auto_posted + wk.same) / wk.posted
            wk["Ceiling: all reposted rejects"] = 100 * (wk.auto_posted + wk.allre) / wk.posted
            wl = wk.melt(id_vars="week", value_vars=["Auto posted, by batch", "If unchanged reposts had stayed auto", "Ceiling: all reposted rejects"],
                         var_name="measure", value_name="auto posting %")
            wl["auto posting %"] = wl["auto posting %"].round(1)
            fig = px.line(wl, x="week", y="auto posting %", color="measure", markers=True, title="Weekly auto posting %",
                          labels={"week": ""})
            fig.update_layout(height=CHART_H, margin=dict(l=0, r=0, t=34, b=0), legend=dict(orientation="h", y=-0.2, title=None))
            st.plotly_chart(fig, use_container_width=True)
            st.caption("Weeks follow the global Date basis. The latest weeks are incomplete: rows still pending are not posted yet, and rejected visits "
                       "may be reposted later, so the 'if unchanged' and ceiling lines rise as those weeks mature.")

        # ------------------------------------------------------------------ LLM validated -> person edited -> posted
        ED_DS = ED + ("_other" if src == "OTHER" else "")
        st.divider()
        st.header("LLM validated → person edited → posted")
        if not (DATA / f"{ED_DS}.parquet").exists():
            st.info(f"No {src} data yet. Run: python .claude/skills/data-analysis/scripts/etl.py --run {ED_DS}")
        else:
            ef = by_basis(load(ED_DS))
            if ef.empty:
                st.info("No LLM-validated visits for this selection (this analysis starts 2026-09-08, when the audit log is complete).")
            else:
                st.caption(f"{src} · {G_BASIS.lower()} · filter {WINDOW_TXT} · actually LLM-validated visits (KPI funnel rule) converted from 2026-09-08 · "
                           f"{freshness(ED_DS)}")
                nv = lambda f: int(f.visits.sum())  # noqa: E731
                posted_f = ef[ef.posted == 1]
                trail = posted_f[posted_f.audit_found == 1]
                as_llm = trail[(trail.edits == "0") & (trail.reason_state != "changed")]
                edited = ef[ef.edits != "0"]
                ed_posted = trail[trail.edits != "0"]
                e = st.columns(5)
                e[0].metric("LLM-validated visits", f"{nv(ef):,}")
                e[1].metric("Posted", f"{nv(posted_f):,}", bo_pct(nv(posted_f), nv(ef)), delta_color="off", delta_arrow="off")
                e[2].metric("Posted as the LLM validated it", f"{nv(as_llm):,}", bo_pct(nv(as_llm), nv(trail)), delta_color="off", delta_arrow="off",
                            help="Posted, with an audit trail: no person edit recorded and the posted reason code is the LLM's. % of posted visits with an audit trail.")
                e[3].metric("Person edited, then posted", f"{nv(ed_posted):,}", bo_pct(nv(ed_posted), nv(trail)), delta_color="off", delta_arrow="off",
                            help="At least one person save (MANUAL entry in the visit audit log) after the LLM's initial validation. % of posted visits with an audit trail.")
                e[4].metric("Posted without audit entries", f"{nv(posted_f) - nv(trail):,}", help="Excluded from the two shares: the log has no matching entry "
                            "(validated before the log started, or the file name join missed), so they cannot be classified.")

                # ---- where every LLM-validated visit ended up (exclusive, first match wins)
                def _bucket(f):
                    out = pd.Series("Person edited, LLM reason code kept (2+ edits)", index=f.index)
                    out[f.edits == "1"] = "Person made ONE edit, LLM reason code kept"
                    out[f.reason_state == "changed"] = "Person edited and changed the reason code"
                    out[f.edits == "0"] = "Person assigned, no edit recorded"
                    out[f.assignee_type != "human"] = "Fields complete, no person involved (90% rule / timing)"
                    out[f.gate_gap == 1] = "Missing / blocked field (ICN, reason, carrier, escalated)"
                    out[f.placement == "AUTO BATCH"] = "In an AUTO batch"
                    return out
                bs = ef.assign(bucket=_bucket(ef), status=ef.posted.map({1: "Posted", 0: "Not posted"})).groupby(["bucket", "status"], as_index=False).visits.sum()
                bk = bs.pivot_table(index="bucket", columns="status", values="visits", aggfunc="sum", fill_value=0)
                for c in ("Posted", "Not posted"):
                    if c not in bk:
                        bk[c] = 0
                bk["visits"] = bk.Posted + bk["Not posted"]
                bk = bk.sort_values("visits", ascending=False).reset_index()
                bk["share %"] = (100 * bk.visits / bk.visits.sum()).round(1)
                bk["posted %"] = (100 * bk.Posted / bk.visits).round(1)
                c1, c2 = st.columns([3, 2])
                fig = px.bar(bs, x="visits", y="bucket", color="status", orientation="h", text="visits", barmode="stack",
                             category_orders={"bucket": bk.bucket.tolist(), "status": ["Posted", "Not posted"]},
                             color_discrete_map={"Posted": C_NEUTRAL, "Not posted": "#c9ced6"},
                             title="Where LLM-validated visits end up (posted vs not posted)", labels={"visits": "visits", "bucket": "", "status": ""})
                fig.update_yaxes(autorange="reversed")
                fig.update_traces(texttemplate="%{text:,}")
                fig.update_layout(height=320, margin=dict(l=0, r=0, t=34, b=0), legend=dict(orientation="h", y=-0.15))
                c1.plotly_chart(fig, use_container_width=True)
                c2.dataframe(bk[["bucket", "visits", "share %", "Posted", "Not posted", "posted %"]].rename(columns={"bucket": "bucket (first match wins)"}),
                             hide_index=True, use_container_width=True, height=260)

                # ---- breakdown of the "ONE edit, LLM reason code kept" bucket
                one = ef[_bucket(ef) == "Person made ONE edit, LLM reason code kept"]
                if not one.empty:
                    n1 = nv(one)
                    st.subheader("Breakdown: person made ONE edit, LLM reason code kept")
                    L1 = {"icn": "ICN", "payment_code": "Payment code", "reason_remark_by_cpt": "Reason / remark per CPT", "attention": "Attention",
                          "remark_desc": "Remark description", "time_frame": "Time frame", "wol": "WOL", "insurance_type": "Insurance type", "aim": "AIM"}
                    # exclusive: every visit lands in exactly one row (fields_changed = how many tested fields the edit touched)
                    f1 = one[one.fields_changed == "1"]
                    rows = [(f"{L1[k]} only", int(f1[f"f_{k}"].sum()), int(f1.loc[f1.posted == 1, f"f_{k}"].sum())) for k in L1 if f"f_{k}" in f1]
                    other1 = nv(f1) - sum(r[1] for r in rows)
                    rows.append(("Another single field", other1, nv(f1[f1.posted == 1]) - sum(r[2] for r in rows)))
                    for lab, key in (("2 fields in the edit", "2"), ("3 fields in the edit", "3"), ("4 or more fields in the edit", "4+"), ("No tracked field", "0")):
                        g = one[one.fields_changed == key]
                        rows.append((lab, nv(g), nv(g[g.posted == 1])))
                    r1 = pd.DataFrame(rows, columns=["what the edit changed", "visits", "posted"])
                    r1 = r1[r1.visits > 0].sort_values("visits", ascending=False)
                    r1["% of these visits"] = (100 * r1.visits / n1).round(1)
                    r1["posted %"] = (100 * r1.posted / r1.visits).round(1)
                    q1, q2 = st.columns([3, 2])
                    fig = px.bar(r1, x="% of these visits", y="what the edit changed", orientation="h", text="% of these visits", color_discrete_sequence=[C_NEUTRAL],
                                 title=f"What the single edit changed ({n1:,} visits, adds to 100%)", labels={"what the edit changed": ""}, hover_data={"visits": ":,"})
                    fig.update_yaxes(autorange="reversed")
                    fig.update_traces(texttemplate="%{text:.1f}%")
                    fig.update_layout(height=320, margin=dict(l=0, r=0, t=34, b=0))
                    q1.plotly_chart(fig, use_container_width=True)
                    q2.dataframe(r1, hide_index=True, use_container_width=True)
                    multi = nv(one[one.fields_changed.isin(["2", "3", "4+"])])
                    st.caption(f"Each visit is in exactly one row. One save can still touch several fields: {multi:,} visits ({bo_pct(multi, n1)}) changed 2 or more, "
                               "and the audit log keeps field names only, so the combination is not split further. 'Payment code only' is most likely a plain "
                               "confirm-and-save (the manual save fills it from client defaults; inferred, not verified).")

                # ---- what the person changed (field names from the audit log; values are never read)
                st.subheader("What people change on edited visits")
                if edited.empty:
                    st.info("No person-edited visits for this selection.")
                else:
                    LABELS = {"icn": "ICN", "payment_code": "Payment code", "reason_remark_by_cpt": "Reason / remark per CPT", "attention": "Attention",
                              "remark_desc": "Remark description", "time_frame": "Time frame", "wol": "WOL", "check_number": "Check number",
                              "payment_status": "Payment status", "payment_source": "Payment source", "insurance_type": "Insurance type",
                              "carrier_code_list": "Carrier code", "aim": "AIM", "insurance_name": "Insurance name", "charge_amount": "Charge amount",
                              "dos": "Date of service", "member_id": "Member ID", "dob": "Date of birth", "group_number": "Group number",
                              "patient_first_name": "Patient first name", "patient_last_name": "Patient last name",
                              "reason_code": "Reason code", "remark_codes_list": "Remark codes"}
                    n_ed = nv(edited)
                    fl = pd.DataFrame({"field": [LABELS[k] for k in LABELS if f"f_{k}" in edited],
                                       "visits": [int(edited[f"f_{k}"].sum()) for k in LABELS if f"f_{k}" in edited]})
                    fl = fl[fl.visits > 0].sort_values("visits", ascending=False)
                    fl["% of edited visits"] = (100 * fl.visits / n_ed).round(1)
                    d1, d2 = st.columns([3, 2])
                    fig = px.bar(fl.head(12), x="% of edited visits", y="field", orientation="h", text="% of edited visits", color_discrete_sequence=[C_NEUTRAL],
                                 title=f"Field changed by the person ({n_ed:,} edited visits; a visit can change several)", labels={"field": ""},
                                 hover_data={"visits": ":,"})
                    fig.update_yaxes(autorange="reversed")
                    fig.update_traces(texttemplate="%{text:.1f}%")
                    fig.update_layout(height=340, margin=dict(l=0, r=0, t=34, b=0))
                    d1.plotly_chart(fig, use_container_width=True)
                    nf = edited.groupby("fields_changed", as_index=False).visits.sum()
                    nf["share %"] = (100 * nf.visits / nf.visits.sum()).round(1)
                    d2.markdown("**Fields changed per edited visit**")
                    d2.dataframe(nf.rename(columns={"fields_changed": "fields changed"}), hide_index=True, use_container_width=True)
                    only_pay = int(edited.loc[edited.fields_changed == "1", "f_payment_code"].sum())
                    icn_llm = 100 * ef["i_icn"].sum() / nv(ef)
                    st.caption(f"Payment code only (nothing else changed): {only_pay:,} visits ({bo_pct(only_pay, n_ed)} of edited). The manual save fills "
                               "payment code, status and source from the client defaults and the LLM path never does, so this is most likely a plain confirm-and-save "
                               f"(inferred from the backend code, not verified in production). The LLM's own log carries an ICN for {icn_llm:.1f}% of LLM-validated "
                               "visits and never a payment code or remark description.")
                    nb = ef[ef.placement != "AUTO BATCH"]
                    g1, g2, g3, g4 = st.columns(4)
                    g1.metric("ICN missing (not in AUTO batch)", bo_pct(nv(nb[nb.icn_missing == 1]), nv(nb)),
                              help="LLM-validated visits outside an AUTO batch with no ICN: they cannot be auto batched or posted until an ICN is added.")
                    g2.metric("Escalated at some point", bo_pct(nv(edited[edited.ever_escalated == 1]), n_ed), help="Share of person-edited visits.")
                    g3.metric("Reason code changed by the person", bo_pct(nv(edited[edited.reason_state == "changed"]), n_ed),
                              help="Share of person-edited visits: the LLM's code is not in the final reason code.")
                    g4.metric("Remark code added by the person", bo_pct(nv(edited[edited.remark_present == 1]), n_ed),
                              help="Share of person-edited visits that carry a remark code. The LLM never supplies one (llm_identified_remark_code is empty on every "
                                   "visit), so a remark code on an edited visit was added by the person. The audit log does not list remark_codes_list as a changed field, "
                                   "so this is read from the final value (inferred, not verified).")
                    # ---- remark code edit as a second factor next to the reason code change
                    xe = edited.assign(reason=edited.reason_state.map({"changed": "reason code changed"}).fillna("reason code kept"),
                                       remark=edited.remark_present.map({1: "remark code added", 0: "no remark code"}))
                    xt = xe.groupby(["reason", "remark"], as_index=False).agg(visits=("visits", "sum"), posted=("visits", lambda s: int(s[xe.loc[s.index, "posted"] == 1].sum())))
                    xt["share of edited %"] = (100 * xt.visits / n_ed).round(1)
                    xt["posted %"] = (100 * xt.posted / xt.visits).round(1)
                    h1, h2 = st.columns([3, 2])
                    fig = px.bar(xt, x="visits", y="reason", color="remark", orientation="h", text="visits", barmode="stack",
                                 title="Edited visits: reason code change × remark code added", labels={"reason": ""})
                    fig.update_traces(texttemplate="%{text:,}")
                    fig.update_layout(height=240, margin=dict(l=0, r=0, t=34, b=0))
                    h1.plotly_chart(fig, use_container_width=True)
                    h2.dataframe(xt, hide_index=True, use_container_width=True)
                    st.caption("Edits are counted from the visit audit log (starts 2026-09-04). Only field names are read, never old or new values. "
                               "Method and numbers: docs/ANALYSIS.md sections 5.7, 5.9 and 5.10.")


# ------------------------------------------------------------------ About
if page == "Definitions & data":
    st.subheader("Definitions")
    st.markdown(f"""
- **File executed** on a day: a distinct file with at least one page converted that day (test files excluded).
- **Posted visit** (same as the KPI funnel): a validated visit whose `page_visits.current_batch_id` is not null and whose batch has status `POSTED`; dated by the global **Date basis** (converted or deposit date, the two KPI dates). Only visits converted from 2026-09-01, because `current_batch_id` is empty before.
- **AI success**: the visit's final `reason_code` (the ground truth) is a real code and equals the AI-identified code.
  A **multi-code truth** (e.g. `CO234,CO16`) counts as a full success if the AI code matches **any one** of its codes; code order is ignored
  (`CO234,CO16` and `CO16,CO234` are the same combination).
  **Failed**: *no code* (AI returned `-`/blank) or *different code*.
- **Exclude 'AI gave no code'** (sidebar toggle, off by default): removes visits where the AI returned no code from the posted visits, so success % = matches / visits the AI gave a code for.
- **Success % at reason-code level** = how often the AI gets that true code right (recall).
- **AI-proposed visits**: visits the AI suggested. Visits added later by users never had an AI code.
- Rates are always computed from summed counts, never averaged.
- **Drill-down display rule**: carrier and reason-code views list only combinations with **more than {MIN_COMBO_VISITS} posted visits**
  (small samples make rates unreliable); the 🔍 switch shows all. Totals and KPIs always include every visit.
""")
    st.subheader("Caveats")
    st.markdown("""
- Execution and Validated visits use the full selected window. The batch-based pages (AI reason code success, KPI funnel, Auto batch outcomes) only use visits converted from 2026-09-01, the first date the batch fields are populated, so their totals cover a shorter period. About 7% of posted transactions cannot be tied to a visit, so posted visits are a lower bound.
- `DOR` (internal code) is not produced by the AI, so it pulls rates down.
- Multi-code truths (e.g. `CO234,CO16`) are credited as full success when the AI gets any one of the codes right (the AI outputs a single code), so those rows are more lenient than single-code rows.
- The latest days/week are incomplete.
""")
    st.subheader("Datasets")
    st.dataframe(pd.DataFrame([{"dataset": n, "rows": m.get("rows"), "from": m.get("date_min"), "to": m.get("date_max"),
                                "last refresh": m.get("last_run"), "file": m.get("file")} for n, m in man.items()]),
                 hide_index=True, width="stretch")
    st.code("python .claude/skills/data-analysis/scripts/etl.py --run-all   # refresh Parquet (read-only DB access)", language="bash")
