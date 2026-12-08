#!/usr/bin/env python3
"""Incremental, read-only ETL: guarded aggregate query -> local Parquet dataset.

Design (cheapest way to give the analyst fast, repeatable data):
  * Extract: only saved/aggregate queries that pass the run_query.py guardrails (reader endpoint,
    READ ONLY session, SELECT-only, PHI columns denied, EXPLAIN scan cap, timeout). Row-level data is never pulled.
  * Incremental: first run backfills --days; later runs re-pull only the last --refresh-days (late updates)
    through today and upsert by key. Old days are never re-scanned (ocr_mf_pdf_pages.convertedDate is unindexed).
  * Load: analysis/data/<dataset>.parquet (zstd) + analysis/data/_manifest.json. Analyses read Parquet, not MySQL.
  * Nothing is ever written to the database.

Usage:
  python etl.py --dataset daily_conversion_summary --query analysis/queries/daily_conversion_summary.sql \
                --keys license_key,converted_date --date-col converted_date --days 60
  python etl.py --show daily_conversion_summary            # print Parquet summary (no DB access)
"""
import argparse, datetime as dt, hashlib, json, sys, time
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import run_query as rq  # noqa: E402  (guardrails: validate, substitute)
sys.path.insert(0, str(HERE.parents[4] / "analysis"))
from rollup import rollup  # noqa: E402

ROOT = rq.ROOT
DATA = ROOT / "analysis" / "data"
MANIFEST = DATA / "_manifest.json"


def load_manifest():
    return json.loads(MANIFEST.read_text(encoding="utf-8-sig")) if MANIFEST.exists() else {}


def extract(sql_text, from_date, to_date, env, timeout, max_scan, params=None):
    sql, _ = rq.substitute(sql_text, {**(params or {}), "from_date": from_date, "to_date": to_date})
    cfg = rq.load_config(env)
    reader = (rq.dotenv_values(env).get("MYSQL_READER_HOST") or "").strip().strip('"').strip("'")
    if not reader or cfg["host"] != reader:
        sys.exit("BLOCKED: reader endpoint (MYSQL_READER_HOST) is required")
    errs = rq.validate(sql, set(cfg["schemas"]))
    if errs:
        sys.exit("BLOCKED by guardrails:\n - " + "\n - ".join(errs))
    conn = rq.connect(cfg)  # forces READ ONLY session
    try:
        with conn.cursor() as cur:
            cur.execute(f"SET SESSION max_execution_time={timeout * 1000}")
            cur.execute("EXPLAIN " + sql)
            est = sum(int(r["rows"]) for r in cur.fetchall() if r.get("rows"))
            if est > max_scan:
                sys.exit(f"BLOCKED: estimated scan {est:,} > {max_scan:,}")
            t0 = time.time()
            cur.execute(sql)
            rows = cur.fetchall()
            return pd.DataFrame(rows), est, round(time.time() - t0, 1), sql
    finally:
        conn.close()


def show(dataset):
    p = DATA / f"{dataset}.parquet"
    df = pd.read_parquet(p)
    print(json.dumps(load_manifest().get(dataset, {}), indent=2))
    print(df.dtypes.to_string())
    print(df.tail(5).to_string(index=False))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset")
    ap.add_argument("--query")
    ap.add_argument("--keys", help="comma-separated unique key columns, e.g. license_key,converted_date")
    ap.add_argument("--date-col", default="converted_date")
    ap.add_argument("--days", type=int, default=15, help="initial backfill window")
    ap.add_argument("--refresh-days", type=int, default=2, help="re-pull this many recent days on incremental runs")
    ap.add_argument("--full", action="store_true", help="ignore existing Parquet and backfill --days")
    ap.add_argument("--env", default=str(ROOT / "config" / "env.prod"))
    ap.add_argument("--timeout", type=int, default=180)
    ap.add_argument("--max-scan", type=int, default=20_000_000)
    ap.add_argument("--show", metavar="DATASET")
    ap.add_argument("--run", metavar="DATASET", help="run a dataset registered in analysis/datasets.json")
    ap.add_argument("--run-all", action="store_true", help="run every registered dataset (incremental)")
    ap.add_argument("--list", action="store_true", help="list registered datasets and their Parquet status")
    ap.add_argument("--rollup", metavar="DATASET", help="roll a dataset up from Parquet (no DB); rates recomputed from sums")
    ap.add_argument("--by", help="rollup grouping columns, e.g. license_key,carrier_code (empty = grand total)")
    ap.add_argument("--since"), ap.add_argument("--until")
    ap.add_argument("--sort", help="rollup sort column (default: the dataset's rate_base)")
    ap.add_argument("--top", type=int, default=25)
    a = ap.parse_args()
    if a.show:
        return show(a.show)
    registry = json.loads((ROOT / "analysis" / "datasets.json").read_text(encoding="utf-8-sig"))
    registry = {n: {**registry[c["extends"]], **c} if "extends" in c else c for n, c in registry.items()}  # *_other reuse the base query/keys/rates with a different schema param
    if a.list:
        man = load_manifest()
        for n, c in registry.items():
            m = man.get(n, {})
            print(f"{n}: {c['description']} | rows={m.get('rows', '-')} range={m.get('date_min', '-')}..{m.get('date_max', '-')} last_run={m.get('last_run', 'never')}")
        return
    if a.rollup:  # derive any level from the single finest-grain Parquet (no DB access)
        c = registry[a.rollup]
        df = pd.read_parquet(DATA / f"{a.rollup}.parquet")
        if a.since:
            df = df[df[c["date_col"]] >= pd.Timestamp(a.since)]
        if a.until:
            df = df[df[c["date_col"]] <= pd.Timestamp(a.until)]
        by = [x for x in (a.by or "").split(",") if x]
        g, skipped = rollup(df, c, by)  # shared logic: analysis/rollup.py (also used by the dashboard)
        if skipped:
            print(f"(not additive at this level, omitted: {', '.join(skipped)})")
        sort_col = a.sort or c.get("rate_base") or g.columns[len(by)]
        g = g.sort_values(sort_col, ascending=False).head(a.top) if len(g) > 1 else g
        print(g.to_string(index=False))
        return
    if a.run_all:  # re-invoke per dataset so each gets its own guarded session
        import subprocess
        for n in registry:
            subprocess.run([sys.executable, str(HERE), "--run", n, "--env", a.env], check=True)
        return
    params = None
    if a.run:
        if a.run not in registry:
            ap.error(f"unknown dataset {a.run}; registered: {', '.join(registry)}")
        c = registry[a.run]
        a.dataset, a.query, a.keys = a.run, str(ROOT / c["query"]), ",".join(c["keys"])
        a.date_col, params = c["date_col"], c.get("params")
        if a.days == 15:  # not overridden on the command line
            a.days = c.get("backfill_days", 15)
    if not (a.dataset and a.query and a.keys):
        ap.error("use --run <dataset>, or give --dataset, --query and --keys")

    DATA.mkdir(parents=True, exist_ok=True)
    out = DATA / f"{a.dataset}.parquet"
    today = dt.date.today()
    keys = a.keys.split(",")
    existing = pd.read_parquet(out) if out.exists() and not a.full else None
    if existing is not None and len(existing):
        last = pd.to_datetime(existing[a.date_col]).max().date()
        from_d = min(last - dt.timedelta(days=a.refresh_days - 1), today)
        mode = "incremental"
    else:
        from_d = today - dt.timedelta(days=a.days - 1)
        mode = "backfill"
    sql_text = Path(a.query).read_text(encoding="utf-8-sig")
    new, est, secs, sql = extract(sql_text, from_d.isoformat(), today.isoformat(), a.env, a.timeout, a.max_scan, params)
    if new.empty:
        print(f"[{a.dataset}] {mode}: no rows for {from_d}..{today}")
        return
    if existing is not None and len(existing) and set(new.columns) != set(existing.columns):
        # query was extended (new/removed columns): old rows lack the new fields -> rebuild the whole window once
        from_d = today - dt.timedelta(days=a.days - 1)
        print(f"[{a.dataset}] schema changed -> rebuilding {from_d}..{today}")
        new, est, secs, sql = extract(sql_text, from_d.isoformat(), today.isoformat(), a.env, a.timeout, a.max_scan, params)
        existing, mode = None, "rebuild"
    new[a.date_col] = pd.to_datetime(new[a.date_col])
    for c in new.columns:  # MySQL SUM()/AVG() return Decimal -> store as numbers
        if new[c].dtype == object and new[c].map(lambda v: type(v).__name__ == "Decimal").any():
            new[c] = pd.to_numeric(new[c].astype(float))
    if existing is not None and len(existing):
        existing[a.date_col] = pd.to_datetime(existing[a.date_col])
        keep = existing[existing[a.date_col] < pd.Timestamp(from_d)]
        df = pd.concat([keep, new], ignore_index=True)
    else:
        df = new
    df = df.drop_duplicates(subset=keys, keep="last").sort_values(keys).reset_index(drop=True)
    df.to_parquet(out, engine="pyarrow", compression="zstd", index=False)

    m = load_manifest()
    m[a.dataset] = {
        "file": str(out.relative_to(ROOT)).replace("\\", "/"), "query": a.query, "keys": keys,
        "rows": int(len(df)), "date_min": str(df[a.date_col].min().date()), "date_max": str(df[a.date_col].max().date()),
        "last_run": dt.datetime.now().isoformat(timespec="seconds"), "mode": mode,
        "pulled_from": from_d.isoformat(), "pulled_rows": int(len(new)), "est_scan_rows": est, "seconds": secs,
        "query_sha": hashlib.sha256(sql_text.encode()).hexdigest()[:16],
    }
    MANIFEST.write_text(json.dumps(m, indent=2), encoding="utf-8")
    print(f"[{a.dataset}] {mode}: pulled {len(new)} rows ({from_d}..{today}) in {secs}s, scan~{est:,}; "
          f"parquet now {len(df)} rows, {m[a.dataset]['date_min']}..{m[a.dataset]['date_max']}, "
          f"{out.stat().st_size/1024:.1f} KB")


if __name__ == "__main__":
    main()
