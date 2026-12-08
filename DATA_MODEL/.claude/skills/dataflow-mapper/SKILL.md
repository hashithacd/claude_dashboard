---
name: dataflow-mapper
description: Method for tracing and documenting how a feature moves data from the Angular UI through the FastAPI backend to MySQL tables, and for keeping docs/DATAFLOW.md and docs/reports in sync. Use when asked how data flows, which table an endpoint touches, or to document or update the flow.
---

# Data-flow mapper

## Sources of truth (read first, in this order)
1. `docs/DATAFLOW.md`: stage table (screen → endpoint → code → tables)
2. `docs/reports/frontend-ml-ng-frontend.md`, `docs/reports/backend-sgh-ml-ocr-service.md`
3. `docs/DATABASE.md`: schema, keys, indexes

## Trace method
1. **Frontend:** find the component, then the service method in `src/app/services/*`, then the HTTP verb and path.
2. **Backend:** find the route in `src/main.py` (`@app.<verb>("/path")`), the `MLAuthorize` feature mapping in `api_feature_mapping.txt`, then the service in `src/services/*` and the repository or model.
3. **Database:** map the ORM model to its table; verify the name in `docs/DATABASE.md`. Note reader vs writer session.
4. **Side effects:** SQS producers (`utils/sqs/sqs_utils.py`), S3, RCMA, Box, audit logs.

## Documenting
- Update the matching stage row in `docs/DATAFLOW.md` in place; drop *inferred* once verified in code.
- Put long-form findings in the relevant report, not in new files. Refresh the header date.
- Finish with `/update-docs`.

## Rules
- Other repos are read-only. Never print secrets. Keep output compact (chain + file:line).
