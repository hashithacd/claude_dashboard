#!/usr/bin/env python3
"""Render schema.json (from analyze_db.py) into a markdown data dictionary.

Usage: python generate_docs.py schema.json out.md [--narrative narrative.md]
The narrative file (hand-written overview/analysis) is placed before the generated reference.
"""
import json, sys
from collections import defaultdict

def human(n):
    n = float(n or 0)
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024: return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024
    return f"{n:.1f} TB"

def rows(t):
    return '' if t['est_rows'] is None else format(int(t['est_rows']), ',')

def esc(x): return "" if x is None else str(x).replace("|", "\|").replace("\n", " ")

def main():
    src, out = sys.argv[1], sys.argv[2]
    narrative = open(sys.argv[sys.argv.index("--narrative") + 1], encoding="utf-8").read() if "--narrative" in sys.argv else ""
    m = json.load(open(src, encoding="utf-8"))
    L = []
    w = L.append
    w(narrative.rstrip() + "\n")
    w("## Schema Reference (auto-generated)\n")
    w("_Row counts are InnoDB estimates from `information_schema` (not exact)._\n")
    for s in m["schemas"]:
        ts = sorted([t for t in m["tables"] if t["schema"] == s], key=lambda t: t["name"])
        w(f"### Schema `{s}` — {len(ts)} objects\n")
        w("| Table | Type | Est. rows | Data | Index | PK | FKs (declared) |")
        w("|---|---|---:|---:|---:|---|---:|")
        for t in ts:
            w(f"| [`{t['name']}`](#{s.replace('_','-').lower()}-{t['name'].replace('_','-').lower()}) | {'VIEW' if t['type']!='BASE TABLE' else 'table'} | "
              f"{rows(t)} | {human(t['data_bytes'])} | {human(t['index_bytes'])} | "
              f"{esc(', '.join(t['primary_key']) or '—')} | {len(t['foreign_keys'])} |")
        w("")
    inferred = defaultdict(list)
    for r in m["inferred_relationships"]: inferred[(r["schema"], r["table"])].append(r)
    for s in m["schemas"]:
        w(f"## `{s}` — table details\n")
        for t in sorted([t for t in m["tables"] if t["schema"] == s], key=lambda t: t["name"]):
            w(f"### {s} {t['name']}\n")
            meta = f"{t['type']} · {t['engine'] or '—'}"
            if t["est_rows"] is not None: meta += f" · ~{int(t['est_rows']):,} rows"
            if t["comment"]: meta += f" · {t['comment']}"
            w(f"_{meta}_\n")
            w("| # | Column | Type | Null | Default | Key | Extra |")
            w("|--:|---|---|:-:|---|:-:|---|")
            for i, c in enumerate(t["columns"], 1):
                w(f"| {i} | `{c['name']}` | {esc(c['type'])} | {'Y' if c['nullable'] else 'N'} | {esc(c['default'])} | {esc(c['key'])} | {esc(c['extra'])} |")
            if t["indexes"]:
                w("\n**Indexes:** " + "; ".join(f"`{n}`{' (unique)' if v['unique'] else ''}({', '.join(v['columns'])})" for n, v in t["indexes"].items()))
            for f in t["foreign_keys"]:
                w(f"\n- **FK** `{f['column']}` → `{f['ref_table']}.{f['ref_column']}` (ON DELETE {f['on_delete']}, ON UPDATE {f['on_update']})")
            for r in inferred.get((s, t["name"]), []):
                w(f"- _Inferred ({r['confidence']})_ `{r['column']}` → `{r['ref_table']}`")
            if t["referenced_by"]:
                w("- Referenced by: " + ", ".join(f"`{x['table']}`" for x in t["referenced_by"]))
            w("")
    w("## Routines\n")
    for r in m["routines"]: w(f"- `{r['schema']}`.`{r['routine_name']}` ({r['routine_type']})")
    open(out, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("wrote", out, len(L), "lines")
main()
