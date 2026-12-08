---
name: db-analyzer
description: Connect to the MySQL database from an env file (default config/env.prod), extract the full schema (tables, columns, keys, indexes, declared and inferred relationships, views, routines) using metadata only, and write everything into a single markdown documentation file. Use when asked to analyze, document, or map a MySQL/OLTP database or its relationships.
---

# DB Analyzer

Metadata-only, read-only analysis of a MySQL database. Never reads table rows (the data may contain PHI/PII).

## Workflow
1. **Config**: read connection details from the env file (`MYSQL_READER_HOST` or `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER_NAME`, `MYSQL_PASSWORD`, `DATABASE*`). Prefer the reader endpoint. Never print or write the password.
2. **Test**: `python .claude/skills/db-analyzer/scripts/analyze_db.py --env config/env.prod --test`
3. **Extract**: `python .claude/skills/db-analyzer/scripts/analyze_db.py --env config/env.prod --out <scratch>/schema.json`
   (`--schemas a,b` to override). Covers tables/views, columns, PK, indexes, declared FKs, inferred relationships, routines, triggers.
4. **Analyze** the JSON in compact form (print summaries, never the whole file): row-count/size ranking, tables without PK, missing indexes, declared vs. inferred relationships, views, duplicated/backup tables.
5. **Document**: write the hand-written narrative (overview, domain model, relationship map, OLTP findings), then
   `python .claude/skills/db-analyzer/scripts/generate_docs.py <scratch>/schema.json docs/DATABASE.md --narrative <scratch>/narrative.md`
   ALL documentation goes into that ONE markdown file.

## Relationship inference (heuristic, label as such)
- Declared FKs come from `information_schema` (authoritative).
- Legacy schemas often declare few or no FKs. Inferred: `<entity>_id` columns matching a table's single PK, and child tables containing a parent's *entire* primary-key column set (natural/composite keys). Backup/copy/old tables are skipped as parents. Shared generic names (e.g. `request_id`) can cause false positives, so verify before relying on them.

## Rules
- Production: connect read-only (`SET SESSION TRANSACTION READ ONLY`), metadata queries only.
- Row counts are InnoDB estimates.
- Keep tool output small; summarize.

