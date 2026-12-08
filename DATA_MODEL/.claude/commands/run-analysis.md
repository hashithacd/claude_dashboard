---
description: Run a prompted data analysis (read-only, aggregate-only) and record the query + findings
argument-hint: <report request, e.g. "files executed per day, last 15 days">
---

Report requested: $ARGUMENTS

Use the `data-analyst` agent (follows the `data-analysis` skill).

1. Check `docs/ANALYSIS.md` catalog and `analysis/data/_manifest.json`; reuse a saved query or Parquet if it covers the request.
2. Otherwise write a new optimized query to `analysis/queries/` (standard header), check `--explain-only`, then run it through `run_query.py` / `etl.py`.
3. Reply with: definition, date range, a compact table, 2–4 insights, caveats.
4. Update `docs/ANALYSIS.md` (catalog row + findings), then `/update-docs`.

Do only the requested analysis. Never write to the database, never output PHI.
