---
description: Trace an endpoint, table or screen across frontend, backend and database
argument-hint: <endpoint | table | screen name>
---

Trace: $ARGUMENTS

Follow the `dataflow-mapper` skill and use the `flow-tracer` agent.

1. Check `docs/DATAFLOW.md`, the two reports and `docs/DATABASE.md` first (Grep). Answer from them if the answer is already there.
2. Otherwise have `flow-tracer` search the repos (screen → service → endpoint → route handler → service/repository → tables) and return a compact chain with `file:line` references.
3. Verify table names against `docs/DATABASE.md`.
4. Edit the matching row in `docs/DATAFLOW.md` in place (remove *inferred* once verified), then reply with the chain in at most 10 lines.
