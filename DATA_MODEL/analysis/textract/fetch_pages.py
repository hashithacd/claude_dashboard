"""Download a sample of split page PDFs from S3 into analysis/data/s3_pages/ (git-ignored). READ-ONLY on S3 (head_object / get_object).
Input: the manifest CSV from queries/textract_sample_pages.sql (run through run_query.py --save). The pages are patient documents (PHI):
they stay on this machine, are never opened or printed by the tooling, and only counts are reported.
Usage: python analysis/textract/fetch_pages.py [--manifest CSV] [--limit 20] [--dry-run]
Sampling: half of the pages from visits whose ICN is missing in the system (icn_missing = 1), half from visits that have one, when available."""
import argparse
import csv
import glob
import re
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import aws_common as A  # noqa: E402

OUT = A.ROOT / "analysis" / "data" / "s3_pages"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", help="CSV from textract_sample_pages.sql (default: newest textract_sample_pages_htrx_*.csv)")
    ap.add_argument("--limit", type=int, default=20, help="pages to fetch (default 20, max 200)")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--dry-run", action="store_true", help="show the plan and the key pattern, no AWS call")
    a = ap.parse_args()
    if not 1 <= a.limit <= 200:
        sys.exit("--limit must be 1..200")
    mf = a.manifest or (sorted(glob.glob(str(A.ROOT / "analysis" / "results" / "textract_sample_pages_htrx_*.csv"))) or [None])[-1]
    if not mf:
        sys.exit("no manifest: run queries/textract_sample_pages.sql through run_query.py --save first")
    d = pd.read_csv(mf)
    half = a.limit // 2
    miss, have = d[d.icn_missing == 1], d[d.icn_missing == 0]
    pick = pd.concat([miss.sample(min(len(miss), half), random_state=a.seed),
                      have.sample(min(len(have), a.limit - min(len(miss), half)), random_state=a.seed)])
    print(f"manifest pages {len(d):,} (ICN missing {len(miss):,}); sample {len(pick)} (ICN missing {int(pick.icn_missing.sum())})")
    if a.dry_run:
        k = pick.iloc[0]
        print("key pattern: <PROFILE>/<license_key>/ocr_splitted/<file_name>/page_<NNNNN>.pdf ; example license", k.license_key)
        return
    env = A.settings()
    s3 = A.boto_session(env).client("s3")
    rows, ok, miss_n, err = [], 0, 0, 0
    for r in pick.itertuples():
        key = A.page_key(env, r.license_key, r.file_name, r.page_number)
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", str(r.file_name))
        local = OUT / str(r.license_key) / safe / f"page_{int(r.page_number):05d}.pdf"
        status, size = "ok", 0
        try:
            if not local.exists():
                local.parent.mkdir(parents=True, exist_ok=True)
                s3.download_file(env["S3_BUCKET_NAME"], key, str(local))
            size = local.stat().st_size
            ok += 1
        except Exception as e:  # noqa: BLE001
            code = getattr(e, "response", {}).get("Error", {}).get("Code", type(e).__name__)
            status = "missing" if code in ("404", "NoSuchKey") else f"error:{code}"
            miss_n += status == "missing"
            err += status != "missing"
        rows.append({"license_key": r.license_key, "file_name": r.file_name, "page_number": r.page_number, "icn_missing": r.icn_missing,
                     "remark_present": r.remark_present, "reason_present": r.reason_present, "local_path": str(local), "bytes": size, "status": status})
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / "_fetched.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"fetched {ok}, not found {miss_n}, errors {err}; index {out.relative_to(A.ROOT)} (git-ignored, contains file names)")


if __name__ == "__main__":
    main()
