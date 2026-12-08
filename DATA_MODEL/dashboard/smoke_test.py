"""Dashboard smoke test. Run: python dashboard/smoke_test.py   (exit code 1 on failure)
Renders the app, exercises the drill-down, checks KPI values and that no database code is present."""
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.chdir(HERE)
from streamlit.testing.v1 import AppTest  # noqa: E402

failures = []
at = AppTest.from_file("app.py", default_timeout=60).run()
if at.exception:
    failures.append(f"render exception: {at.exception[0].value[:200]}")
kpi = {m.label: m.value for m in at.metric}  # Execution page (default)
at.radio(key="g_page").set_value("AI reason code success").run()  # sidebar navigation: only the selected page renders
kpi.update({m.label: m.value for m in at.metric})
for label in ("Files executed (sum of daily)", "Pages converted", "Posted visits", "AI success"):
    if label not in kpi:
        failures.append(f"missing KPI: {label}")

import pandas as pd  # noqa: E402
from lib import (BAR_PX, CHART_MAX, CHART_MIN, CHART_ROWS_MAX, MIN_COMBO_VISITS, VISIBLE_BARS,  # noqa: E402
                 chart_height, scroll_height, success_chart)

# drill-down chart: top-to-bottom = given (success-rate) order, all rows drawn, 15 visible in a scroll box
_f = pd.DataFrame({"carrier_code": [f"C{i}" for i in range(40)], "success_rate_pct": [100 - i * 2.0 for i in range(40)],
                   "posted_visits": [50] * 40})
_fig = success_chart(_f, "carrier_code", "t")
if _fig.layout.yaxis.autorange != "reversed" or list(_fig.layout.yaxis.categoryarray)[:2] != ["C0", "C1"]:
    failures.append("chart is not listed top-to-bottom in success-rate order")
if len(_fig.data[0].y) != 40 or _fig.layout.height != BAR_PX * 40 + 80:
    failures.append("chart must draw all rows at a fixed bar height (so it scrolls)")
if scroll_height() != VISIBLE_BARS * BAR_PX + 80 or VISIBLE_BARS != 15:
    failures.append("scroll box must show 15 bars")
if len(success_chart(pd.concat([_f] * 20, ignore_index=True), "carrier_code", "t").data[0].y) != CHART_ROWS_MAX:
    failures.append("chart row cap not applied")

# screen adaptation: chart height tracks the viewport, clamped, with a safe default
if not (chart_height(600) == 390 and chart_height(1200) == CHART_MAX and chart_height(300) == CHART_MIN
        and chart_height(None) == chart_height(800) and chart_height("abc") == chart_height(800)):
    failures.append("chart_height does not scale/clamp with the viewport")
for vh in (650, 800, 1000):  # the app must render at several screen heights
    a = AppTest.from_file("app.py", default_timeout=60)
    a.query_params["vh"] = str(vh)
    a.run()
    if a.exception:
        failures.append(f"render failed at vh={vh}: {a.exception[0].value[:120]}")


def table(at, first_col):
    return next((d.value for d in at.dataframe if first_col in d.value.columns and "posted visits" in d.value.columns), None)


client = next(s for s in at.selectbox if s.label == "Client")
client.select(client.options[1]).run()
carrier = next(s for s in at.selectbox if s.label.startswith("Carrier"))
carrier.select(carrier.options[1]).run()
if at.exception:
    failures.append(f"drill-down exception: {at.exception[0].value[:200]}")

# display rules: default shows only > MIN_COMBO_VISITS combinations, sorted by success % high -> low
for first_col in ("carrier", "true reason code"):
    t = table(at, first_col)
    if t is None or t.empty:
        failures.append(f"no {first_col} table rendered")
        continue
    if t["posted visits"].min() <= MIN_COMBO_VISITS:
        failures.append(f"{first_col}: row with <= {MIN_COMBO_VISITS} visits shown by default")
    if not t["success %"].is_monotonic_decreasing:
        failures.append(f"{first_col}: not sorted by success % descending")
default_rows = len(table(at, "carrier"))

# switch on: every combination, including <= MIN_COMBO_VISITS
next(x for x in at.toggle if "Show all" in x.label).set_value(True).run()
all_t = table(at, "carrier")
if len(all_t) <= default_rows or all_t["posted visits"].min() > MIN_COMBO_VISITS:
    failures.append("'Show all combinations' did not reveal small combinations")
if at.exception:
    failures.append(f"toggle exception: {at.exception[0].value[:200]}")
print(f"carriers shown: {default_rows} by default -> {len(all_t)} with switch on")

src = "".join((HERE / f).read_text(encoding="utf-8") for f in ("app.py", "lib.py"))
# Validated visits page: both date bases and both sources render with a KPI
at.radio(key="g_page").set_value("Validated visits").run()
for basis in ("Converted date", "Deposit date"):
    at.radio(key="g_basis").set_value(basis).run()
    vv = {m.label: m.value for m in at.metric}
    if at.exception or "Validated visits" not in vv:
        failures.append(f"validated visits page failed on {basis}: {at.exception}")
at.radio(key="g_src").set_value("OTHER").run()
if at.exception or "Validated visits" not in {m.label for m in at.metric}:
    failures.append("validated visits page failed for OTHER")
at.radio(key="g_src").set_value("HTRX").run()

# KPI funnel page: renders for both sources with the six KPIs
at.radio(key="g_page").set_value("KPI funnel").run()
for source in ("HTRX", "OTHER"):
    at.radio(key="g_src").set_value(source).run()
    labels = {m.label for m in at.metric}
    need = {"# pages sent to SGH", "Visit validation % (LLM)","% of CARCs suggested", "% of CARCs > 90% accuracy",
            "Auto posted / total posted", "Manually posted / total posted"}
    if at.exception or not need <= labels:
        failures.append(f"KPI funnel page failed for {source}: {at.exception}")
    else:
        print(source, {m.label: m.value for m in at.metric})
at.radio(key="g_src").set_value("HTRX").run()

# Auto batch outcomes page: renders for both sources with posting % tiles
at.radio(key="g_page").set_value("Auto batch outcomes").run()
for source in ("HTRX", "OTHER"):
    at.radio(key="g_src").set_value(source).run()
    labels = {m.label for m in at.metric}
    if at.exception:
        failures.append(f"Auto batch outcomes page failed for {source}: {at.exception}")
    elif source == "HTRX" and not {"Visits in AUTO batches", "Auto posted, by batch", "If unchanged reposts had stayed auto",
                                   "LLM-validated visits", "Posted as the LLM validated it", "Person edited, then posted"} <= labels:
        failures.append(f"Auto batch outcomes tiles missing for {source}: {labels}")
    else:
        print(source, {m.label: m.value for m in at.metric})
at.radio(key="g_src").set_value("HTRX").run()

bad = re.findall(r"pymysql|mysql|sqlalchemy|dotenv|env\.prod|connect\(", src, re.I)
if bad:
    failures.append(f"database-access tokens in dashboard code: {bad}")

print("KPIs:", kpi)
print("FAIL: " + "; ".join(failures) if failures else "PASS: renders, drill-down works, no database access in dashboard code")
sys.exit(1 if failures else 0)
