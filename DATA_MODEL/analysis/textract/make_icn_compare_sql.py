"""Build a SQL file that compares the ICN Textract found on each page with the ICN stored in the system, for the user to run in their OWN
MySQL client (reader endpoint). It does not touch the database and prints no patient value.
Why not run_query.py: the guardrails deny matching icn against a value (CLAUDE.md rule 2); a guardrail change needs the user's approval.
Input : analysis/data/textract_extract/*.json (from run_textract.py --extract; PHI, local)
Output: analysis/data/textract_extract/compare_icn.sql (contains the Textract ICN candidates = PHI, git-ignored)
        analysis/data/textract_extract/compare_icn_pages.csv (page label p01.. -> license, file, page, whether Textract found a candidate)
Result columns per page (counts only): page_label, visits, system_has_icn, exact_match, match_ignoring_spaces_dashes.
Usage: python analysis/textract/make_icn_compare_sql.py [--schema sgh-ocr-correspondence-htrx]"""
import argparse
import csv
import glob
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EX = ROOT / "analysis" / "data" / "textract_extract"
ICN_KEY = re.compile(r"\b(icn|dcn|tcn|claim\s*(?:number|no|#|id)|document control)", re.I)
SAFE = re.compile(r"^[A-Za-z0-9._/#\- ]{3,40}$")


def candidate(vals):
    """Best ICN candidate from the page's Textract output: the ICN query answer, else the first form field whose key looks like an ICN."""
    for q in vals.get("queries", []):
        if q.get("alias") == "icn" and q.get("answer", "").strip():
            return q["answer"].strip(), "query"
    for kv in vals.get("key_values", []):
        if ICN_KEY.search(kv.get("key", "")) and kv.get("value", "").strip():
            return kv["value"].strip(), "form"
    return None, None


def lit(s):
    return "'" + s.replace("\\", "\\\\").replace("'", "''") + "'"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--schema", default="sgh-ocr-correspondence-htrx")
    a = ap.parse_args()
    files = sorted(glob.glob(str(EX / "*_p*.json")))
    if not files:
        sys.exit("no extracted pages: run run_textract.py --limit 20 --yes --extract first")
    selects, pages = [], []
    for i, f in enumerate(files, 1):
        v = json.loads(Path(f).read_text(encoding="utf-8"))
        pg = v["page"]
        label = f"p{i:02d}"
        cand, src = candidate(v)
        ok = bool(cand) and bool(SAFE.match(cand))
        pages.append({"page_label": label, "license_key": pg["license_key"], "file_name": pg["file_name"], "page_number": pg["page_number"],
                      "textract_candidate": "yes (" + src + ")" if ok else ("rejected: odd characters or length" if cand else "none"),
                      "icn_in_system_when_sampled": pg["icn_in_system"]})
        exact = f"SUM(CASE WHEN t.icn = {lit(cand)} THEN 1 ELSE 0 END)" if ok else "NULL"
        loose = (f"SUM(CASE WHEN REPLACE(REPLACE(t.icn, ' ', ''), '-', '') = {lit(re.sub(r'[ -]', '', cand))} THEN 1 ELSE 0 END)") if ok else "NULL"
        selects.append(
            f"SELECT '{label}' AS page_label, COUNT(*) AS visits,\n"
            f"       SUM(CASE WHEN t.icn IS NULL OR t.icn = '' OR t.icn = 'null' THEN 0 ELSE 1 END) AS system_has_icn,\n"
            f"       {exact} AS exact_match,\n       {loose} AS match_ignoring_spaces_dashes\n"
            f"FROM `{a.schema}`.`ocr_mf_transaction_summary` t\n"
            f"WHERE t.license_key = {int(pg['license_key'])} AND t.file_name = {lit(pg['file_name'])} AND t.page_number = {int(pg['page_number'])}\n"
            f"  AND t.is_validated = 1")
    head = ("-- Textract vs system ICN, per sampled page. Counts only (no ICN is selected). Run on the READER endpoint in your own MySQL client.\n"
            "-- This file contains the ICN values Textract found (PHI): keep it local, do not commit or share it.\n"
            "-- visits = validated visits on the page; system_has_icn = those with an ICN stored; exact_match / match_ignoring_spaces_dashes =\n"
            "-- visits whose stored ICN equals the Textract ICN (NULL = Textract produced no usable candidate for that page).\n")
    (EX / "compare_icn.sql").write_text(head + "\nUNION ALL\n".join(selects) + "\nORDER BY page_label;\n", encoding="utf-8")
    with open(EX / "compare_icn_pages.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(pages[0]))
        w.writeheader()
        w.writerows(pages)
    have = sum(p["textract_candidate"].startswith("yes") for p in pages)
    print(f"{len(pages)} pages, {have} with a usable Textract ICN candidate; wrote compare_icn.sql and compare_icn_pages.csv in {EX.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
