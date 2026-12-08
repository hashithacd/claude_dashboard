---
description: Apply token-optimized working rules for the rest of the task
---

Work in fully token-optimized mode from now on:

1. Delegate broad exploration (many files, other repos) to `Explore` subagents; ask for a compact report with a word limit.
2. Never print whole files, JSON dumps or full query results. Summarize: counts, top-N, names only.
3. Read only the needed line ranges; use Grep/Glob before Read.
4. Use scripts (`.claude/skills/*/scripts`) to do repetitive work and print one summary line.
5. Batch independent tool calls in one message; do not re-read files already in context.
6. Metadata only from databases (information_schema); no row data.
7. Short replies: result first, no restating the request, no option surveys.
8. Write documentation once, into the single `docs/` markdown files; update in place rather than adding new files.

Task context: $ARGUMENTS
