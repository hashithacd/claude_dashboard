---
description: Sync docs/ after any change (index, dataflow, report headers) and keep CLAUDE.md accurate
---

1. List `docs/` and `docs/reports/`; make sure `docs/README.md` lists every file with a one-line purpose and its last-updated date.
2. Make sure `docs/DATAFLOW.md` reflects the latest reports and `docs/DATABASE.md` (endpoints, tables, lifecycles). Fix contradictions in place.
3. Make sure every doc/report header has source, date and refresh command.
4. If the folder layout, commands, agents or rules changed, update `CLAUDE.md` (keep it short).
5. Reply with the list of files changed, one line each. Do not create new markdown files outside `docs/`.
