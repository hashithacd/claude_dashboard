---
description: Re-explore the frontend or backend and overwrite its saved report in docs/reports
argument-hint: frontend | backend
---

Refresh the saved report for: $ARGUMENTS

1. Read the existing report in `docs/reports/` (frontend → `frontend-ml-ng-frontend.md`, backend → `backend-sgh-ml-ocr-service.md`) so only changes need exploring.
2. Launch the `code-explorer` agent on the matching repo (paths in CLAUDE.md), asking for a word-limited report that covers: stack/commands, routes/endpoints, layers/jobs/integrations, data flow with tables, config key names, gotchas. Mention what the existing report already says and ask it to verify and report differences.
3. Overwrite the report file, keep its header (source, date = today, refresh command), and mark unverified claims.
4. Run `/update-docs` to propagate changes into `docs/DATAFLOW.md` and `docs/README.md`.
5. Reply with a 3-line summary of what changed.
