"""Data layer for the dashboard. READS PARQUET ONLY: no database driver, no credentials, no env file."""
import json
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "analysis" / "data"
sys.path.insert(0, str(ROOT / "analysis"))
from rollup import rollup as _rollup  # noqa: E402  (shared with etl.py --rollup)

# Controller: drill-down views show only combinations with MORE than this many posted visits by default
# (rates on tiny samples are misleading, e.g. 1 of 1 = 100%). The UI switch shows everything.
MIN_COMBO_VISITS = 20

# Layout controller: the landing view (filters + KPIs + charts) must fit the browser viewport.
# Everything above the charts (Streamlit header, title, tabs, filters, KPIs, gaps) takes about LANDING_OVERHEAD px.
LANDING_OVERHEAD, CHART_MIN, CHART_MAX, DEFAULT_VH = 210, 200, 460, 800


def chart_height(vh):
    """Landing chart height in px for a viewport of `vh` px; clamped so small screens stay readable
    and large screens do not get stretched charts."""
    try:
        vh = int(vh)
    except (TypeError, ValueError):
        vh = DEFAULT_VH
    return max(CHART_MIN, min(CHART_MAX, vh - LANDING_OVERHEAD))


# one colour per meaning, used everywhere
C_OK, C_NOCODE, C_WRONG, C_NEUTRAL = "#2a9d8f", "#e9c46a", "#e76f51", "#4c78a8"


VISIBLE_BARS, BAR_PX, CHART_ROWS_MAX = 15, 26, 500  # drill-down charts: 15 bars visible, scroll for the rest


def scroll_height():
    """Pixel height of the scrollable box that shows exactly VISIBLE_BARS bars (+ title and axis)."""
    return VISIBLE_BARS * BAR_PX + 80


def success_chart(frame, label_col, title, limit=CHART_ROWS_MAX, selected=None):
    """Horizontal success-rate bars, listed TOP TO BOTTOM in the order of `frame` (callers pass it sorted by
    success rate). The y axis is reversed so the first row is at the top; every bar shows `rate% (n=visits)`.
    All rows are drawn (up to `limit`) at a fixed bar height, so the chart is taller than the viewport box
    and scrolls inside it."""
    n_total = len(frame)
    frame = frame.head(limit)
    frame = frame.assign(label=frame.success_rate_pct.map("{:.1f}%".format) + "  (n="
                         + frame.posted_visits.astype(int).map("{:,}".format) + ")")
    fig = px.bar(frame, x="success_rate_pct", y=label_col, orientation="h", text="label",
                 color="success_rate_pct", color_continuous_scale=[C_WRONG, C_NOCODE, C_OK], range_color=[0, 100])
    fig.update_traces(textposition="outside", cliponaxis=False)
    if selected is not None and selected in set(frame[label_col]):  # highlight the picked row, dim the others
        fig.update_traces(selectedpoints=[list(frame[label_col]).index(selected)], unselected=dict(marker=dict(opacity=0.45)))
    # axis tick text carries the count too: outside bar labels are dropped for zero-length (0%) bars; y values stay the
    # plain codes so click selection still returns the code
    codes = list(frame[label_col])
    fig.update_yaxes(categoryorder="array", categoryarray=codes, autorange="reversed",
                     tickmode="array", tickvals=codes,
                     ticktext=[f"{c}  ·  {t}" for c, t in zip(codes, frame["label"])])
    fig.update_layout(title=f"{title} (first {len(frame)} of {n_total})" if n_total > len(frame) else title,
                      xaxis_title="AI success %", yaxis_title=None, coloraxis_showscale=False,
                      xaxis_range=[0, 118], margin=dict(t=40, b=10, r=10), height=BAR_PX * len(frame) + 80,
                      bargap=0.25)
    return fig


REGISTRY = json.loads((ROOT / "analysis" / "datasets.json").read_text(encoding="utf-8"))


def manifest():
    p = DATA / "_manifest.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


@st.cache_data(show_spinner=False)
def _read(name, mtime):  # mtime in the key => cache refreshes automatically when the ETL rewrites the file
    df = pd.read_parquet(DATA / f"{name}.parquet")
    df["license_key"] = df["license_key"].astype(str)
    return df


ETL_SCRIPT = ROOT / ".claude" / "skills" / "data-analysis" / "scripts" / "etl.py"


STATE, LOG = DATA / "_refresh.json", DATA / "_refresh.log"
_RUNNER = (  # runs the ETL, then records the outcome; started detached so it outlives reruns / the browser tab
    "import json, subprocess, sys, datetime as d\n"
    "st, log, etl, root = sys.argv[1:5]\n"
    "r = subprocess.run([sys.executable, etl, '--run-all'], cwd=root, stdout=open(log, 'w'), stderr=subprocess.STDOUT)\n"
    "s = json.load(open(st)); s.update(state='done' if r.returncode == 0 else 'failed', rc=r.returncode,\n"
    "                                 ended=d.datetime.now().isoformat(timespec='seconds'))\n"
    "json.dump(s, open(st, 'w'))\n")


def refresh_status(stale_after=1800):
    """{'state': 'idle'|'running'|'done'|'failed', 'started', 'ended', 'tail'}; a run older than stale_after s counts as failed."""
    import datetime as dt
    try:
        s = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": "idle"}
    if s.get("state") == "running" and (dt.datetime.now() - dt.datetime.fromisoformat(s["started"])).total_seconds() > stale_after:
        s["state"] = "failed"
    try:
        s["tail"] = "\n".join(LOG.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-30:])
    except OSError:
        s["tail"] = ""
    return s


def start_refresh():
    """Start the guarded ETL (`etl.py --run-all`) as a detached background process and return at once; the dashboard keeps
    serving the local Parquet meanwhile. The ETL owns all DB access and credentials, this module still only reads Parquet."""
    import datetime as dt
    import subprocess
    if refresh_status()["state"] == "running":
        return False
    STATE.write_text(json.dumps({"state": "running", "started": dt.datetime.now().isoformat(timespec="seconds")}), encoding="utf-8")
    flags = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if sys.platform == "win32" else 0
    subprocess.Popen([sys.executable, "-c", _RUNNER, str(STATE), str(LOG), str(ETL_SCRIPT), str(ROOT)], cwd=ROOT,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
    return True


def load(name):
    p = DATA / f"{name}.parquet"
    if not p.exists():
        st.error(f"Missing {p.name}. Run: python .claude/skills/data-analysis/scripts/etl.py --run {name}")
        st.stop()
    return _read(name, p.stat().st_mtime)


def rollup(df, name, by):
    g, _ = _rollup(df, REGISTRY[name], by)
    return g
