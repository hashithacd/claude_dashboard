# Documentation index

All project documentation lives here. Keep this index current (`/update-docs`).

| File | Purpose | Refresh |
|---|---|---|
| [DATAFLOW.md](DATAFLOW.md) (upd. 2026-10-01) | End-to-end flow: screen → endpoint → backend code → tables; status lifecycles; risks | `/trace-flow`, `/update-docs` |
| [DATABASE.md](DATABASE.md) (upd. 2026-10-01) | Full MySQL schema, relationships (declared + inferred), OLTP findings, per-table dictionary | `/refresh-db-docs` |
| [ANALYSIS.md](ANALYSIS.md) (upd. 2026-10-13) | Data-analysis guardrails, Parquet ETL design, query catalog, findings (files executed per day, 3-month context, AI success drill-down, HTRX vs OTHER client sets) | `/run-analysis` |
| [DASHBOARD.md](DASHBOARD.md) (upd. 2026-10-13) | Streamlit dashboard over Parquet (Execution tab HTRX/OTHER toggle): run, design rules, current views, testing, how to enhance | `/dashboard` |
| [reports/ocr-execution-clients-by-month-2026.md](reports/ocr-execution-clients-by-month-2026.md) (2026-10-20) | One-time report: clients (license keys) executing the OCR workflow, pages / files / validated visits by month, 2026, HTRX and OTHER | re-run the guarded queries |
| [KPI_FUNNEL_CALCULATION.md](KPI_FUNNEL_CALCULATION.md) (upd. 2026-10-19) | HTRX-only step-by-step calculation of the six KPI funnel metrics: sources, datasets, formulas, assumptions, check queries | `/dashboard` |
| [reports/frontend-ml-ng-frontend.md](reports/frontend-ml-ng-frontend.md) (upd. 2026-10-01) | Saved exploration of the Angular app: routes, services, ~100 endpoints | `/refresh-report frontend` |
| [reports/backend-sgh-ml-ocr-service.md](reports/backend-sgh-ml-ocr-service.md) (upd. 2026-10-01) | Saved exploration of the FastAPI service: processes, routes, queues, integrations, config | `/refresh-report backend` |

Last updated: 2026-10-13.

## Reading order
1. `DATAFLOW.md` for the big picture.
2. A report for layer detail.
3. `DATABASE.md` for table and column detail.

## Conventions
- Each doc header shows source, capture date and refresh command.
- Inferred or unverified facts are labelled.
- No secrets in any doc.
