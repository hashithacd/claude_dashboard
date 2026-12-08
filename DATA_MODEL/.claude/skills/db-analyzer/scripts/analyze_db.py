#!/usr/bin/env python3
"""MySQL schema analyzer (metadata only, read-only).

Reads connection details from an env file, connects to MySQL, and extracts
tables, columns, keys, indexes, declared foreign keys and *inferred*
relationships (naming-convention based) from information_schema.

It NEVER reads table row data - only metadata - so it is safe for PHI/PII
databases. The session is forced READ ONLY.

Usage:
    python analyze_db.py --env config/env.prod --out schema.json
    python analyze_db.py --env config/env.prod --schemas db1,db2 --out schema.json
    python analyze_db.py --env config/env.prod --test            # connectivity check only
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import pymysql
from dotenv import dotenv_values


def load_config(env_path):
    cfg = {k: (v or "").strip().strip('"').strip("'") for k, v in dotenv_values(env_path).items()}
    host = cfg.get("MYSQL_READER_HOST") or cfg.get("MYSQL_HOST")
    if not host:
        sys.exit("No MYSQL_READER_HOST / MYSQL_HOST in env file")
    schemas = [cfg[k] for k in cfg if k == "DATABASE" or (k.startswith("DATABASE_") and "POOL" not in k)]
    return {
        "host": host,
        "port": int(cfg.get("MYSQL_PORT") or 3306),
        "user": cfg.get("MYSQL_USER_NAME") or cfg.get("MYSQL_USER"),
        "password": cfg.get("MYSQL_PASSWORD"),
        "schemas": [s for s in schemas if s],
    }


def connect(c):
    conn = pymysql.connect(
        host=c["host"], port=c["port"], user=c["user"], password=c["password"],
        connect_timeout=15, read_timeout=120, cursorclass=pymysql.cursors.DictCursor,
        charset="utf8mb4",
    )
    with conn.cursor() as cur:
        cur.execute("SET SESSION TRANSACTION READ ONLY")
    return conn


def q(conn, sql, args=None):
    with conn.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchall()


def lower_keys(rows):
    return [{k.lower(): v for k, v in r.items()} for r in rows]


def extract_schema(conn, schema):
    ph = (schema,)
    tables = lower_keys(q(conn, """
        SELECT TABLE_NAME, TABLE_TYPE, ENGINE, TABLE_ROWS, DATA_LENGTH, INDEX_LENGTH,
               AUTO_INCREMENT, CREATE_TIME, UPDATE_TIME, TABLE_COLLATION, TABLE_COMMENT
        FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s ORDER BY TABLE_NAME""", ph))
    cols = lower_keys(q(conn, """
        SELECT TABLE_NAME, COLUMN_NAME, ORDINAL_POSITION, COLUMN_TYPE, DATA_TYPE, IS_NULLABLE,
               COLUMN_DEFAULT, COLUMN_KEY, EXTRA, COLUMN_COMMENT, GENERATION_EXPRESSION
        FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s
        ORDER BY TABLE_NAME, ORDINAL_POSITION""", ph))
    idx = lower_keys(q(conn, """
        SELECT TABLE_NAME, INDEX_NAME, NON_UNIQUE, SEQ_IN_INDEX, COLUMN_NAME, INDEX_TYPE, CARDINALITY
        FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=%s
        ORDER BY TABLE_NAME, INDEX_NAME, SEQ_IN_INDEX""", ph))
    fks = lower_keys(q(conn, """
        SELECT k.CONSTRAINT_NAME, k.TABLE_NAME, k.COLUMN_NAME, k.ORDINAL_POSITION,
               k.REFERENCED_TABLE_SCHEMA, k.REFERENCED_TABLE_NAME, k.REFERENCED_COLUMN_NAME,
               r.UPDATE_RULE, r.DELETE_RULE
        FROM information_schema.KEY_COLUMN_USAGE k
        JOIN information_schema.REFERENTIAL_CONSTRAINTS r
          ON r.CONSTRAINT_SCHEMA=k.CONSTRAINT_SCHEMA AND r.CONSTRAINT_NAME=k.CONSTRAINT_NAME
        WHERE k.TABLE_SCHEMA=%s AND k.REFERENCED_TABLE_NAME IS NOT NULL
        ORDER BY k.TABLE_NAME, k.CONSTRAINT_NAME, k.ORDINAL_POSITION""", ph))
    checks = []
    try:
        checks = lower_keys(q(conn, """
            SELECT tc.TABLE_NAME, cc.CONSTRAINT_NAME, cc.CHECK_CLAUSE
            FROM information_schema.CHECK_CONSTRAINTS cc
            JOIN information_schema.TABLE_CONSTRAINTS tc
              ON tc.CONSTRAINT_SCHEMA=cc.CONSTRAINT_SCHEMA AND tc.CONSTRAINT_NAME=cc.CONSTRAINT_NAME
            WHERE cc.CONSTRAINT_SCHEMA=%s""", ph))
    except pymysql.MySQLError:
        pass
    routines = lower_keys(q(conn, """
        SELECT ROUTINE_NAME, ROUTINE_TYPE FROM information_schema.ROUTINES
        WHERE ROUTINE_SCHEMA=%s""", ph))
    triggers = lower_keys(q(conn, """
        SELECT TRIGGER_NAME, EVENT_OBJECT_TABLE, ACTION_TIMING, EVENT_MANIPULATION
        FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA=%s""", ph))
    return tables, cols, idx, fks, checks, routines, triggers


def singular(word):
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith("ses"):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def infer_relationships(model):
    """Infer FKs that are not declared, from `<entity>_id` / `<entity>Id` naming.

    Confidence: high = name matches table AND type matches the target PK;
                medium = name matches table, type differs / target not a PK.
    """
    declared = {(f["schema"], f["table"], f["column"]) for t in model["tables"].values() for f in t["foreign_keys"]}
    # lookup: normalized table name -> list of (schema, table)
    lookup = defaultdict(list)
    for key, t in model["tables"].items():
        if t["type"] != "BASE TABLE":
            continue
        norm = re.sub(r"[^a-z0-9]", "", t["name"].lower())
        lookup[norm].append(key)
        lookup[singular(norm)].append(key)

    inferred = []
    for key, t in model["tables"].items():
        if t["type"] != "BASE TABLE":
            continue
        for c in t["columns"]:
            if c["is_pk"] and len(t["primary_key"]) == 1:
                continue  # a lone PK 'id' is the table's own key
            if (t["schema"], t["name"], c["name"]) in declared:
                continue
            m = re.match(r"^(.*?)[_]?(id|Id|ID)$", c["name"])
            if not m or not m.group(1):
                continue
            base = re.sub(r"[^a-z0-9]", "", m.group(1).lower())
            cands = [k for k in lookup.get(base, []) + lookup.get(singular(base), []) if k != key]
            cands = list(dict.fromkeys(cands))
            # prefer same schema
            cands.sort(key=lambda k: k[0] != t["schema"])
            for ck in cands[:1]:
                tgt = model["tables"][ck]
                if len(tgt["primary_key"]) != 1:
                    continue
                pk = tgt["primary_key"][0]
                pk_col = next(x for x in tgt["columns"] if x["name"] == pk)
                same_type = pk_col["data_type"] == c["data_type"]
                inferred.append({
                    "schema": t["schema"], "table": t["name"], "column": c["name"],
                    "ref_schema": tgt["schema"], "ref_table": tgt["name"], "ref_column": pk,
                    "confidence": "high" if same_type else "medium",
                    "basis": "name+type match" if same_type else "name match, type differs",
                })
    inferred += infer_composite(model, declared, {(i["schema"], i["table"], i["column"]) for i in inferred})
    return inferred


GENERIC = {"id", "auto_id", "display", "license_key", "licensekey", "status", "name", "user", "created_at", "updated_at"}


def infer_composite(model, declared, seen):
    """Natural-key inference: table T references table U when T contains all of U's
    primary-key columns (and that key is specific: composite, or a non-generic single column)."""
    out = []
    skip = re.compile(r"(backup|_copy|_old|_bu$|-bu$)", re.I)
    bases = [(k, t) for k, t in model["tables"].items()
             if t["type"] == "BASE TABLE" and t["primary_key"] and not skip.search(t["name"])]
    for ck, child in model["tables"].items():
        if child["type"] != "BASE TABLE":
            continue
        ccols = {c["name"] for c in child["columns"]}
        for pk_key, parent in bases:
            if pk_key == ck or parent["schema"] != child["schema"]:
                continue
            pk = parent["primary_key"]
            if not set(pk) <= ccols:
                continue
            if len(pk) == 1 and pk[0].lower() in GENERIC:
                continue
            if set(pk) == set(child["primary_key"]):
                continue  # same key = copy/extension table, not a reference
            if any((child["schema"], child["name"], c) in declared | seen for c in pk):
                continue
            out.append({
                "schema": child["schema"], "table": child["name"], "column": ",".join(pk),
                "ref_schema": parent["schema"], "ref_table": parent["name"], "ref_column": ",".join(pk),
                "confidence": "high" if len(pk) > 1 or pk[0].endswith("_id") else "medium",
                "basis": "shares full primary-key column set",
            })
    return out


def build_model(conn, schemas):
    model = {"schemas": {}, "tables": {}, "routines": [], "triggers": []}
    for s in schemas:
        tables, cols, idx, fks, checks, routines, triggers = extract_schema(conn, s)
        model["schemas"][s] = {"tables": len(tables)}
        for t in tables:
            model["tables"][(s, t["table_name"])] = {
                "schema": s, "name": t["table_name"], "type": t["table_type"], "engine": t["engine"],
                "est_rows": t["table_rows"], "data_bytes": t["data_length"], "index_bytes": t["index_length"],
                "auto_increment": t["auto_increment"], "created": str(t["create_time"]),
                "updated": str(t["update_time"]), "comment": t["table_comment"],
                "columns": [], "primary_key": [], "indexes": {}, "foreign_keys": [],
                "referenced_by": [], "checks": [],
            }
        for c in cols:
            t = model["tables"][(s, c["table_name"])]
            t["columns"].append({
                "name": c["column_name"], "type": c["column_type"], "data_type": c["data_type"],
                "nullable": c["is_nullable"] == "YES", "default": c["column_default"],
                "key": c["column_key"], "is_pk": c["column_key"] == "PRI", "extra": c["extra"],
                "comment": c["column_comment"], "generated": c["generation_expression"] or None,
            })
            if c["column_key"] == "PRI":
                t["primary_key"].append(c["column_name"])
        for i in idx:
            t = model["tables"][(s, i["table_name"])]
            e = t["indexes"].setdefault(i["index_name"], {
                "unique": not i["non_unique"], "type": i["index_type"], "columns": []})
            e["columns"].append(i["column_name"])
        grouped = {}
        for f in fks:
            g = grouped.setdefault((f["table_name"], f["constraint_name"]), {
                "name": f["constraint_name"], "columns": [], "ref_schema": f["referenced_table_schema"],
                "ref_table": f["referenced_table_name"], "ref_columns": [],
                "on_update": f["update_rule"], "on_delete": f["delete_rule"]})
            g["columns"].append(f["column_name"])
            g["ref_columns"].append(f["referenced_column_name"])
        for (tn, _), g in grouped.items():
            t = model["tables"][(s, tn)]
            for col, rcol in zip(g["columns"], g["ref_columns"]):
                t["foreign_keys"].append({**{k: v for k, v in g.items() if k not in ("columns", "ref_columns")},
                                          "schema": s, "table": tn, "column": col, "ref_column": rcol})
        for ch in checks:
            model["tables"][(s, ch["table_name"])]["checks"].append(
                {"name": ch["constraint_name"], "clause": ch["check_clause"]})
        model["routines"] += [{**r, "schema": s} for r in routines]
        model["triggers"] += [{**r, "schema": s} for r in triggers]

    for t in model["tables"].values():
        for f in t["foreign_keys"]:
            tgt = model["tables"].get((f["ref_schema"], f["ref_table"]))
            if tgt:
                tgt["referenced_by"].append({"schema": t["schema"], "table": t["name"],
                                             "column": f["column"], "ref_column": f["ref_column"]})
    model["inferred_relationships"] = infer_relationships(model)
    return model


def serialize(model):
    out = dict(model)
    out["tables"] = list(model["tables"].values())
    return out


def default(o):
    return str(o)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", default="config/env.prod")
    ap.add_argument("--schemas", help="comma-separated; default = DATABASE* keys in env file")
    ap.add_argument("--out", default="schema.json")
    ap.add_argument("--test", action="store_true", help="only test the connection")
    a = ap.parse_args()

    cfg = load_config(a.env)
    schemas = a.schemas.split(",") if a.schemas else cfg["schemas"]
    print(f"Connecting to {cfg['host']}:{cfg['port']} as {cfg['user']} (read-only)...")
    conn = connect(cfg)
    info = q(conn, "SELECT VERSION() v, CURRENT_USER() u, @@read_only ro, @@time_zone tz")[0]
    print("Connected:", {k.lower(): v for k, v in info.items()})
    if a.test:
        print("Visible schemas:", [r["Database"] for r in q(conn, "SHOW DATABASES")])
        return
    model = build_model(conn, schemas)
    conn.close()
    Path(a.out).write_text(json.dumps(serialize(model), indent=2, default=default), encoding="utf-8")
    print(f"Wrote {a.out}: {len(model['tables'])} tables, "
          f"{sum(len(t['foreign_keys']) for t in model['tables'].values())} declared FKs, "
          f"{len(model['inferred_relationships'])} inferred relationships")


if __name__ == "__main__":
    main()

