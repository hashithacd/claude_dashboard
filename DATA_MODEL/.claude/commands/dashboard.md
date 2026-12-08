---
description: Start, test or enhance the Parquet-based Streamlit dashboard
argument-hint: [run | test | <enhancement request>]
---

Request: $ARGUMENTS

Follow `docs/DASHBOARD.md` (design rules apply to every change).

- **run** (or empty): `streamlit run dashboard/app.py` (http://localhost:8501). If data looks stale, first `python .claude/skills/data-analysis/scripts/etl.py --run-all`.
- **test**: run `python dashboard/smoke_test.py` (render, drill-down interaction, zero exceptions, KPI values, no database tokens in `dashboard/*.py`).
- **enhancement**: change `dashboard/app.py` / `lib.py` only.
  1. Read from existing datasets through `analysis/rollup.py`; if the data is missing, use `/run-analysis` to extend the dataset first (extend before you add).
  2. Never import a database driver, read `config/env.prod`, or query MySQL from the dashboard.
  3. Rates from summed counts; respect `sum_across`; keep the colour mapping.
  3b. Keep the landing view of each tab inside the viewport at any resolution (use `CHART_H` from `chart_height(vh)`, never a fixed pixel height; keep the top padding that clears Streamlit's header); drill-downs follow the display rule (> 20 posted visits via `MIN_COMBO_VISITS`, show-all switch, "N of M shown", sorted by success %; ranked charts list top to bottom in that order and show 15 bars in a scrollable box via `success_chart` + `scroll_height()` from `lib.py`).
  4. Run the smoke test, then update `docs/DASHBOARD.md` (views table, date) and `/update-docs`.

Keep replies short: what changed, how verified.

