# DATA_MODEL — SGH ML OCR data model & data-flow knowledge base

Purpose: one place that documents how the **frontend** (`ml-ng-frontend`), **backend** (`sgh-ml-ocr-service`) and **MySQL** database fit together, for OLTP / real-time analysis and decision making. This repo holds documentation, analysis scripts and Claude tooling. It holds no application code.

## Related repositories (read-only from here)
- Frontend: `C:\Users\chathurangad\SGH_ALL_PROJECTS\ml-ng-frontend` (Angular 15)
- Backend: `C:\Users\chathurangad\SGH_ALL_PROJECTS\sgh-ml-ocr-service` (FastAPI, Python)
- Database: MySQL 8 on RDS, reader endpoint, schemas `sgh-ocr-correspondence-htrx` (HTRX clients), `sgh-ocr-correspondence` (OTHER clients, needs a `DATABASE_*` entry in env.prod) and `sgh-ocr-posting-management`

## Layout
```
CLAUDE.md                     this file (always loaded)
config/env.prod               DB connection (secret, git-ignored) — never print or copy values
docs/
  README.md                   index of all documentation
  DATAFLOW.md                 end-to-end flow: screen → endpoint → code → tables
  DATABASE.md                 full schema, relationships, OLTP findings (auto-generated reference)
  ANALYSIS.md                 guardrails, ETL design, query catalog, analysis findings (grows on request)
  DASHBOARD.md                dashboard design rules, current views, how to run/test/enhance
  reports/                    saved exploration reports (reuse these before re-exploring)
    frontend-ml-ng-frontend.md
    backend-sgh-ml-ocr-service.md
dashboard/                    Streamlit UI over Parquet ONLY (app.py, lib.py); streamlit run dashboard/app.py
analysis/
  rollup.py                   shared rollup logic (rates from sums, additivity rules) for etl.py and dashboard
  datasets.json               registry: dataset -> query, keys, date column (etl.py --run <dataset>); `<dataset>_other` = same query on schema `sgh-ocr-correspondence` (OTHER clients)
  queries/                    parametrized, optimized SQL feeding the ETL
  reports/                    standalone final SQL, directly runnable in any MySQL client
  data/                       Parquet datasets + _manifest.json (git-ignored)
  results/, query_log.jsonl   CSV exports and audit log (git-ignored)
  textract/                   S3 page fetch + AWS Textract field check (aws_common.py, fetch_pages.py, run_textract.py); see docs/ANALYSIS.md 5.11
.claude/
  settings.json               permissions (shared)
  commands/                   /token-optimize /refresh-report /refresh-db-docs /trace-flow /update-docs /run-analysis /dashboard
  agents/                     code-explorer, schema-analyst, flow-tracer, data-analyst
  skills/db-analyzer/         MySQL metadata extraction + docs generator
  skills/data-analysis/       guarded query runner + Parquet ETL
  skills/dataflow-mapper/     method for tracing and documenting flows
  skills/kpi-funnel/          data-owner rules for pages, LLM validation, batch and posting KPIs; read before adding or changing any KPI
```

## Rules (always)
1. **Token-optimized**: read the saved docs in `docs/` first; delegate broad exploration to agents with word-limited reports; summarize tool output; no dumps of files, JSON or query results; short replies. See `/token-optimize`.
2. **Database is strictly read-only.** Schema work: `information_schema` only (db-analyzer). Data analysis: only through `.claude/skills/data-analysis/scripts/run_query.py` / `etl.py` (reader endpoint, aggregate-only, PHI columns denied, scan cap, timeout, audit log). Never use the `mysql` CLI or ad-hoc connections, never read row-level/PHI data, never run INSERT/UPDATE/DELETE/DDL, never weaken the guardrails (the only exceptions: `visit_number` as a JOIN KEY inside `JOIN ... ON`, nowhere else, approved 2026-10-02; and `icn` as a PRESENCE TEST only, `icn IS [NOT] NULL` or `icn =|<>|!= ''`, never selected, grouped, joined or matched against a value, approved 2026-10-27; and `visit_audit_history_log.data_value` only as a FIELD-NAME test, `JSON_CONTAINS_PATH(data_value,'one','$.<field>')` or `JSON_SEARCH(data_value,'one','<field>',NULL,'$[*].field_key')`, never its old/new values, approved 2026-11-09; and `icn = '<plain literal>'` (3 to 40 chars of letters, digits . _ / # - space, at most 60 literals per query, aggregate-only so only match counts come back) for the Textract accuracy comparison, approved by the user 2026-11-09; guardrail changes need user approval and a case in `test_guardrails.py`). Results may be stored locally as Parquet in `analysis/data/` (git-ignored).
3. **Secrets**: never print or write values from `config/env.prod`, and never copy them into docs.
4. **Other repos are read-only** from this project. Suggest changes there; do not edit them.
5. **Documentation lives in `docs/`.** Update existing files in place and keep `docs/README.md` current. Do not create ad-hoc markdown elsewhere. Every report or doc has a header with source, date and refresh command.
6. **Display rule for drill-downs:** show only carrier/reason combinations with > 20 posted visits (`MIN_COMBO_VISITS`), with a show-all switch, "N of M shown", sorted by success rate; ranked charts list top to bottom in that order, 15 bars visible in a scrollable box. Dashboard landing views must fit the viewport at any resolution (sized from `?vh=` via `chart_height`, clear of Streamlit's top bar); never hard-code landing chart heights.
7. **Data window:** every Parquet dataset holds the last 3 months (`backfill_days: 92` in `analysis/datasets.json`); state the actual available range when it is shorter.
9. **S3 pages and Textract (approved 2026-11-09):** split page PDFs are patient documents. `analysis/textract/` reads them from S3 read-only (credentials only in `config/env.prod`, placeholders `AWS_*` / `S3_BUCKET_NAME`, never printed), stores them in git-ignored `analysis/data/s3_pages/`, and reports only presence flags, counts and confidences. Never print or summarise page content or extracted text in the conversation (on request, `run_textract.py --extract` writes the exact extracted data to git-ignored `analysis/data/textract_extract/` for the user to open, 2026-11-09); Textract calls cost money, so run only with `--yes` and a stated page limit.
8. **Mark certainty.** Table access or relationships inferred from names or heuristics are labelled *inferred* or *unverified*.
10. **Project scope (git):** the git root is `TEST_ALL`, shared with unrelated projects (`CLAIM_VIEWER`, `HL7`, `HTRx`, `TEST ALL`, ...). Work only inside `DATA_MODEL/`. Never stage, commit, push, edit or read anything outside it. Stage by explicit path under `DATA_MODEL/` (never `git add -A`, `.` from the root or `commit -a`), run `git diff --cached --name-only` before every commit, and unstage anything outside `DATA_MODEL/` first. Never touch other projects' staged files, secrets or configs.

## Standard workflows (use the commands)
| Need | Command |
|---|---|
| Re-explore frontend/backend and store the report | `/refresh-report frontend\|backend` |
| Re-extract schema and regenerate `docs/DATABASE.md` | `/refresh-db-docs` |
| Trace an endpoint / table / screen across layers | `/trace-flow <name>` |
| After any change, sync the docs and index | `/update-docs` |
| Run a prompted data report (saved query + Parquet + findings) | `/run-analysis <request>` |
| Start / test / enhance the dashboard (Parquet only, never MySQL) | `/dashboard [run\|test\|<change>]` |
| Switch to compact working mode | `/token-optimize` |

## Key domain facts
- Tenancy is by `license_key`; put it first in predicates. Few FKs are declared, so relationships are implicit natural keys (`license_key, file_name, page_number, visit_number, batch_id`).
- Pipeline: ingest → OCR → extraction → LLM enrichment → scrubbing → validation → escalation → assignment → batch → approve & post (RCMA). Details in `docs/DATAFLOW.md`.
- Use the writer session after writes (replica lag). `ocr_posting_request_details` lives in two schemas; live data is in `sgh-ocr-posting-management`.
