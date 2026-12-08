---
name: data-analysis
description: Guarded, read-only analysis of the SGH OCR MySQL data. Runs saved aggregate queries through a guardrail runner, loads results incrementally into local Parquet (ETL), and records queries and findings in docs/ANALYSIS.md. Use for execution volumes, daily/period summaries, and other prompted reports.
---

# Data analysis (read-only, aggregate-only)

## Principles
- **Only what is asked.** Run the report the user prompted; no extra analysis. Growing catalog: each new report = one saved query.
- **Database is never modified.** All access goes through `scripts/run_query.py` or `scripts/etl.py`.
- **Parquet first.** If `analysis/data/_manifest.json` already covers the date range, answer from Parquet (no DB hit). Refresh only when stale.

## Guardrails (enforced in code, `run_query.py`)
Reader endpoint only · READ ONLY session · single SELECT/WITH · write/DDL/file/lock keywords blocked · only env schemas · PHI/PII columns denied by name (`visit_number` alone may be used as a JOIN KEY inside `JOIN ... ON`, never selected/filtered/grouped; patient names, dob, member/patient ids, OCR text, addresses, ICN, check number, visit number, request/response objects, ...) · aggregate-only (GROUP BY or aggregate function) · EXPLAIN scan cap (20M rows) · 120 s server timeout · 1000-row cap · every run logged to `analysis/query_log.jsonl` (metadata only). Never bypass or edit guardrails to make a query pass; change the query instead. Any guardrail change needs the user's approval, a test case in `scripts/test_guardrails.py`, and a run of that file (`python .claude/skills/data-analysis/scripts/test_guardrails.py`).

## Workflow
1. **Clarify the metric** only if ambiguous; otherwise state the definition used (e.g. "file executed = file with pages converted that day, test files excluded").
2. **Reuse / extend first**: look in `analysis/datasets.json`, `analysis/queries/` and the `docs/ANALYSIS.md` catalog. A coarser level or extra metric of an existing dataset = `etl.py --rollup` or extending that query (add columns; the ETL auto-rebuilds on schema change). New query/Parquet only for a different grain or source.
3. **New query**: write `analysis/queries/<name>.sql` with the header (name, purpose, params, source, definition, perf, created). Use `{from_date}`, `{to_date}` or `days=N` params. Schema = `` `sgh-ocr-correspondence-htrx` `` (or `sgh-ocr-posting-management`).
4. **Optimize before running**: scan big tables once (CTE), filter by date + `license_key` first, avoid `SELECT *`, `--explain-only` to check the estimated scan. Note: `ocr_mf_pdf_pages.convertedDate` is unindexed; `document_uploaded_date` is indexed with `license_key`.
5. **Run**: `python .claude/skills/data-analysis/scripts/run_query.py --query analysis/queries/<name>.sql --param days=15 [--save]`
6. **ETL to Parquet** (for anything that will be reused or trended):
   `python .claude/skills/data-analysis/scripts/etl.py --dataset <name> --query analysis/queries/<name>.sql --keys <k1,k2> --days 15`
   Datasets keep the **last 3 months** (`backfill_days: 92`). Register it in `analysis/datasets.json` and run `etl.py --run <dataset>` (incremental: last 2 days re-pulled, upsert by key; `--run-all`, `--list`). Read any level without the DB: `etl.py --rollup <dataset> --by <cols>` (rates from summed counts; non-additive distinct counts auto-omitted via `sum_across`).
7. **Document** in `docs/ANALYSIS.md`: add/refresh the catalog row and the findings (numbers + the definition). Then `/update-docs`.

## Standing rules (apply to EVERY analysis)
Every report must produce: (1) parametrized query in `analysis/queries/` at the finest useful grain, (2) an entry in `analysis/datasets.json` (with `rates` and `sum_across` for non-additive columns), (3) one Parquet via `etl.py --run <dataset>`, (4) one standalone runnable `.sql` in `analysis/reports/` (optimized: single pass, `WITH ROLLUP` for multi-level; no `{params}`, literal editable dates, rules in the header), (5) docs in `docs/ANALYSIS.md` (catalog + definition + findings).
- Reuse the business definitions in `docs/ANALYSIS.md` §3c (posted visit, LLM success, file executed). Add new terms there.
- Exclude test files (`LOWER(file_name) NOT LIKE '%test%'`). Day-grain additive counts in Parquet; rates computed from summed counts, never averaged.
- **Display rule:** drill-downs list only carrier/reason combinations with **> 20 posted visits** (constant `MIN_COMBO_VISITS` in `dashboard/lib.py`, `posted_visits > 20` in standalone SQL). Provide a show-all switch, state "N of M shown", sort by success rate. Totals/KPIs/Parquet always include everything.
- Success/failure metrics: define both sides, split failures by reason, and report any alternative denominator that materially changes the headline.
- Before writing a query, probe unknown status/code columns with small aggregate queries (GROUP BY) through `run_query.py`; never assume values. State coverage caveats (date ranges where links/data are missing).
- Cross-check: Parquet totals must equal the standalone report totals.

## Output rules
Report concise tables and 2–4 bullet insights. State date range and definition. Mark data caveats (e.g. `blank_page` is 0 everywhere, likely because blank pages are removed during scrubbing; unverified).

**Guardrail exceptions (user-approved):** `visit_number` only as a JOIN key (2026-10-02); `icn` only as a presence test `icn IS [NOT] NULL` / `icn =|<>|!= ''` (2026-10-27, regex `ICN_PRESENCE` in `run_query.py`, cases in `test_guardrails.py`). `visit_audit_history_log.data_value` only as a field-name test (`JSON_CONTAINS_PATH(data_value,'one','$.<field>')` for the dict shape, `JSON_SEARCH(data_value,'one','<field>',NULL,'$[*].field_key')` for the array shape): shows WHICH fields an edit changed, never the old/new values (2026-11-09; cases in `test_guardrails.py`). `icn = '<plain literal>'` (no wildcard, 3 to 40 chars, max 60 per query, aggregate-only; LIKE / IN / functions / columns stay denied) to count how often a candidate ICN (e.g. from Textract) equals the stored one (2026-11-09; cases in `test_guardrails.py`).
