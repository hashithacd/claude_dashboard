---
description: Re-extract the MySQL schema (metadata only) and regenerate docs/DATABASE.md
---

Use the `db-analyzer` skill and `schema-analyst` agent.

1. `python .claude/skills/db-analyzer/scripts/analyze_db.py --env config/env.prod --test`, then extract to the scratchpad `schema.json`.
2. Compare with the previous `docs/DATABASE.md` (table count, new/dropped tables, new FKs, row-count shifts). Print only the differences.
3. Update the hand-written narrative `.claude/skills/db-analyzer/narrative.md` for any changes (summary numbers, risks).
4. `python .claude/skills/db-analyzer/scripts/generate_docs.py <scratch>/schema.json docs/DATABASE.md --narrative .claude/skills/db-analyzer/narrative.md`
5. Run `/update-docs`. Never print credentials or read row data.
