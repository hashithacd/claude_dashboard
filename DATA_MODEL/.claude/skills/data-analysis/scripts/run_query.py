#!/usr/bin/env python3
"""Guarded, read-only, aggregate-only SQL runner for the SGH OCR database.

Guardrails (all enforced before and during execution):
  1. Reader endpoint only (MYSQL_READER_HOST); session forced READ ONLY.
  2. One statement, must start with SELECT or WITH; write/DDL/file/lock/sleep keywords rejected.
  3. Only the schemas configured in the env file; system schemas rejected.
  4. PHI/PII columns are denied by name (patient names, dob, member/patient ids, OCR text, addresses, ICN, ...).
  5. Aggregate-only: query must use GROUP BY or an aggregate function (no row dumps).
  6. EXPLAIN pre-check: refuses if estimated scanned rows exceed --max-scan.
  7. Server-side timeout (max_execution_time) and a row cap on the result.
  8. Every run is appended to analysis/query_log.jsonl (no result data, only metadata).

Usage:
  python run_query.py --query analysis/queries/daily_conversion_summary.sql --param days=15
  python run_query.py --sql "SELECT COUNT(*) c FROM `sgh-ocr-correspondence-htrx`.ocr_mf_pdf_details" --name adhoc
  python run_query.py --query ... --explain-only
"""
import argparse, csv, datetime as dt, hashlib, json, re, sys, time
from pathlib import Path

HERE = Path(__file__).resolve()
ROOT = HERE.parents[4]  # DATA_MODEL
sys.path.insert(0, str(HERE.parents[2] / "db-analyzer" / "scripts"))
from analyze_db import load_config, connect  # noqa: E402
from dotenv import dotenv_values  # noqa: E402

DENY_COLUMNS = {
    "patient_first_name", "patient_middle_name", "patient_last_name", "dob", "member_id", "patient_id",
    "subscriber_id", "group_number", "ocr_string", "keyword_found_text", "mailing_address",
    "correspondence_address", "payer_address", "posted_address", "tracker_address", "icn", "aim",
    "attention", "edit_reason", "request_object", "response_object", "cpts", "reason_remark_by_cpt",
    "old_value", "new_value", "data_value", "check_number", "visit_number", "chartnumber",
    "patient_name", "patient_dob", "patient_uid", "password", "client_secret",
}
# Denied columns that may be used as JOIN KEYS ONLY (never selected, filtered, grouped or ordered). Keep this list tiny.
JOIN_KEY_ONLY = {"visit_number"}
# Presence-test exception for ICN (approved 2026-10-27, auto-posting diagnosis): the column may appear ONLY as
# `[alias.]icn IS [NOT] NULL` or `[alias.]icn =|<>|!= ''` / 'null' (empty or the word null, nothing else), so it can be counted
# as present/blank but never selected, grouped, ordered, compared with another column or matched against a value.
ICN_PRESENCE = re.compile(r"(?<![A-Za-z0-9_])(?:[A-Za-z0-9_]+\.)?icn(?![A-Za-z0-9_])\s+IS\s+(?:NOT\s+)?NULL(?![A-Za-z0-9_])|(?<![A-Za-z0-9_])(?:[A-Za-z0-9_]+\.)?icn(?![A-Za-z0-9_])\s*(?:=|<>|!=)\s*(?:''|'null')(?![A-Za-z0-9_'])",
                          re.I)
# Match-test exception for ICN (approved by the user 2026-11-09, Textract accuracy comparison): `[alias.]icn = '<literal>'` with a plain literal
# (letters, digits and . _ / # - space; 3 to 40 chars, no wildcard), at most ICN_MATCH_MAX literals per query. Aggregate-only still applies, so
# the result can only be a COUNT / SUM of matches. LIKE, IN, ranges, functions on icn, comparison with a column, and icn in SELECT / GROUP BY /
# ORDER BY / ON stay denied. The candidate values come from our own Textract output; the DB value is never returned.
ICN_MATCH_MAX = 60
ICN_MATCH = re.compile(r"(?<![A-Za-z0-9_])(?:[A-Za-z0-9_]+\.)?icn(?![A-Za-z0-9_])\s*=\s*'[A-Za-z0-9._/# \-]{3,40}'", re.I)
# Field-key exception for the visit audit log (approved 2026-11-09, auto-batch edit analysis): visit_audit_history_log.data_value holds
# {field_name: {old_value, new_value}}. It may appear ONLY as `JSON_CONTAINS_PATH([alias.]data_value, 'one'|'all', '$.<field_name>' ...)`,
# a 0/1 test whether a field was part of an edit. The values (old / new), the key list, wildcards, nested paths and any other use of
# the column stay denied, so no value can be selected, grouped, filtered or compared.
DATA_VALUE_KEYS = re.compile(
    r"JSON_CONTAINS_PATH\s*\(\s*(?:[A-Za-z0-9_]+\.)?data_value\s*,\s*'(?:one|all)'(?:\s*,\s*'\$\.[A-Za-z_][A-Za-z0-9_]*')+\s*\)", re.I)
# Array form of the same log (INITIAL_VALIDATION rows are [{field_key, old_value, new_value}, ...]): the field NAME may be tested with
# `JSON_SEARCH([alias.]data_value, 'one', '<field_name>', NULL, '$[*].field_key') [IS [NOT] NULL]`. The path is pinned to field_key, so
# only field names can be matched, never old_value / new_value.
DATA_VALUE_FIELD_KEY = re.compile(
    r"JSON_SEARCH\s*\(\s*(?:[A-Za-z0-9_]+\.)?data_value\s*,\s*'one'\s*,\s*'[a-z][a-z0-9_]*'\s*,\s*NULL\s*,\s*'\$\[\*\]\.field_key'\s*\)"
    r"(?:\s+IS\s+(?:NOT\s+)?NULL(?![A-Za-z0-9_]))?", re.I)
ON_CLAUSE = re.compile(r"\bON\b(.*?)(?=\b(?:INNER|LEFT|RIGHT|CROSS|FULL|JOIN|WHERE|GROUP|ORDER|HAVING|LIMIT|UNION)\b|\)|$)",
                       re.I | re.S)
FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|REPLACE|GRANT|REVOKE|CALL|SET|LOCK|UNLOCK|LOAD|"
    r"HANDLER|DO|PREPARE|EXECUTE|OUTFILE|DUMPFILE|SLEEP|BENCHMARK|GET_LOCK|INTO)\b", re.I)
SYSTEM_SCHEMAS = re.compile(r"\b(information_schema|performance_schema|mysql|sys)\b", re.I)
AGGREGATE = re.compile(r"\b(COUNT|SUM|AVG|MIN|MAX|GROUP_CONCAT)\s*\(|\bGROUP\s+BY\b", re.I)


def strip_sql(sql):
    """Remove string literals and comments so keyword checks see only code."""
    # single left-to-right pass so a quote inside a comment (or a dash pair inside a string) is handled correctly
    pat = re.compile(r"'(?:[^'\\]|\\.|'')*'|\"(?:[^\"\\]|\\.|\"\")*\"|/\*.*?\*/|(?:--|#)[^\n]*", re.S)
    return pat.sub(lambda m: "''" if m.group(0)[0] in "'\"" else " ", sql).strip()


def validate(sql, allowed_schemas):
    if len(ICN_MATCH.findall(sql)) > ICN_MATCH_MAX:
        return [f"too many icn match literals (max {ICN_MATCH_MAX})"]
    sql = ICN_MATCH.sub(" TRUE ", sql)
    sql = DATA_VALUE_FIELD_KEY.sub(" TRUE ", DATA_VALUE_KEYS.sub(" TRUE ", ICN_PRESENCE.sub(" TRUE ", sql)))  # validation copy only; the executed SQL is the original
    code = strip_sql(sql)
    body = code.rstrip(";").strip()
    errs = []
    if ";" in body:
        errs.append("multiple statements are not allowed")
    if not re.match(r"(?i)^(SELECT|WITH)\b", body):
        errs.append("must start with SELECT or WITH")
    m = FORBIDDEN.search(body)
    if m:
        errs.append(f"forbidden keyword: {m.group(1).upper()}")
    if SYSTEM_SCHEMAS.search(body):
        errs.append("system schemas are not allowed")
    for s in re.findall(r"`([^`]+)`\s*\.", body):
        if s not in allowed_schemas:
            errs.append(f"schema not allowed: {s}")
    # Join-key exception: identifiers in JOIN_KEY_ONLY may appear ONLY inside `JOIN ... ON <condition>`; they are
    # never allowed in SELECT / WHERE / GROUP BY / ORDER BY / HAVING, so the value can't be returned or filtered on.
    # The ON text is cut at the first closing parenthesis or next clause keyword, so anything after that is
    # checked as normal code (fail-safe).
    on_text = " ".join(ON_CLAUSE.findall(body))
    outside = ON_CLAUSE.sub(" ", body)
    on_ids = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", on_text.lower()))
    idents = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", outside.lower())) | (on_ids - JOIN_KEY_ONLY)
    bad = sorted(idents & DENY_COLUMNS)
    if bad:
        errs.append("PHI/PII columns denied: " + ", ".join(bad))
    if not AGGREGATE.search(body):
        errs.append("aggregate-only: use GROUP BY or COUNT/SUM/AVG/MIN/MAX")
    return errs


def substitute(sql, params):
    p = dict(params)
    if "days" in p:
        days = int(p["days"])
        if not 1 <= days <= 366:
            sys.exit("days must be 1..366")
        today = dt.date.today()
        p.setdefault("to_date", today.isoformat())
        p.setdefault("from_date", (today - dt.timedelta(days=days - 1)).isoformat())
    for k, v in p.items():
        if not re.fullmatch(r"[A-Za-z0-9_\-]+", str(v)):
            sys.exit(f"unsafe value for param {k}")
        if k.endswith("_date") and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(v)):
            sys.exit(f"{k} must be YYYY-MM-DD")
    missing = set(re.findall(r"\{(\w+)\}", sql)) - set(p)
    if missing:
        sys.exit("missing params: " + ", ".join(sorted(missing)))
    for k, v in p.items():
        sql = sql.replace("{" + k + "}", str(v))
    return sql, p


def render(cols, rows, show):
    out = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for r in rows[:show]:
        out.append("| " + " | ".join("" if r[c] is None else str(r[c]) for c in cols) + " |")
    if len(rows) > show:
        out.append(f"... {len(rows) - show} more rows (see CSV with --save)")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--query", help="path to a saved .sql file")
    g.add_argument("--sql", help="inline SQL (ad hoc)")
    ap.add_argument("--name", help="label for logs/CSV (default: file stem)")
    ap.add_argument("--param", action="append", default=[], help="key=value (repeatable)")
    ap.add_argument("--env", default=str(ROOT / "config" / "env.prod"))
    ap.add_argument("--max-rows", type=int, default=1000)
    ap.add_argument("--max-scan", type=int, default=20_000_000, help="max estimated rows from EXPLAIN")
    ap.add_argument("--timeout", type=int, default=120, help="seconds, server-side")
    ap.add_argument("--show", type=int, default=40, help="rows to print")
    ap.add_argument("--save", action="store_true", help="write CSV to analysis/results/")
    ap.add_argument("--explain-only", action="store_true")
    a = ap.parse_args()

    raw = Path(a.query).read_text(encoding="utf-8-sig") if a.query else a.sql
    name = a.name or (Path(a.query).stem if a.query else "adhoc")
    params = dict(p.split("=", 1) for p in a.param)
    sql, params = substitute(raw, params)

    cfg = load_config(a.env)
    reader = (dotenv_values(a.env).get("MYSQL_READER_HOST") or "").strip().strip('"').strip("'")
    if not reader or cfg["host"] != reader:
        sys.exit("BLOCKED: reader endpoint (MYSQL_READER_HOST) is required")

    errs = validate(sql, set(cfg["schemas"]))
    if errs:
        print("BLOCKED by guardrails:\n - " + "\n - ".join(errs))
        sys.exit(2)

    log = {"ts": dt.datetime.now().isoformat(timespec="seconds"), "name": name, "params": params,
           "sha256": hashlib.sha256(sql.encode()).hexdigest()[:16]}
    conn = connect(cfg)
    try:
        with conn.cursor() as cur:
            cur.execute(f"SET SESSION max_execution_time={a.timeout * 1000}")
            cur.execute("EXPLAIN " + sql)
            est = sum(int(r["rows"]) for r in cur.fetchall() if r.get("rows"))
            log["explain_est_rows"] = est
            print(f"[guardrails ok] est. rows scanned (EXPLAIN sum): {est:,}")
            if est > a.max_scan:
                log["status"] = "blocked_scan"
                print(f"BLOCKED: estimated scan {est:,} > --max-scan {a.max_scan:,}. Add a date/license_key filter.")
                sys.exit(3)
            if a.explain_only:
                return
            t0 = time.time()
            cur.execute(sql)
            rows = cur.fetchmany(a.max_rows + 1)
            cols = [d[0] for d in cur.description]
            log["seconds"] = round(time.time() - t0, 2)
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        log["status"] = "error"
        log["error"] = str(e)[:200]
        print("ERROR:", str(e)[:300])
        sys.exit(1)
    finally:
        conn.close()
        logfile = ROOT / "analysis" / "query_log.jsonl"
        logfile.parent.mkdir(parents=True, exist_ok=True)
        with logfile.open("a", encoding="utf-8") as f:
            f.write(json.dumps(log) + "\n")

    truncated = len(rows) > a.max_rows
    rows = rows[: a.max_rows]
    log_ok = {"rows": len(rows), "truncated": truncated, "status": "ok"}
    print(f"[{name}] {len(rows)} rows{' (TRUNCATED at max-rows)' if truncated else ''} in {log['seconds']}s\n")
    print(render(cols, rows, a.show))
    if a.save:
        out = ROOT / "analysis" / "results" / f"{name}_{dt.datetime.now():%Y%m%d_%H%M%S}.csv"
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
        print(f"\nsaved: {out}")
    with (ROOT / "analysis" / "query_log.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({**log, **log_ok}) + "\n")


if __name__ == "__main__":
    main()
