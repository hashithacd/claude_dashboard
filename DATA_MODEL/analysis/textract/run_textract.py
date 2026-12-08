"""Run AWS Textract (AnalyzeDocument: FORMS + TABLES + QUERIES) on the fetched page PDFs and report which posting fields it can find.
Output: analysis/results/textract_fields_<ts>.csv (git-ignored): one row per page with PRESENCE FLAGS, COUNTS and CONFIDENCES only.
No extracted text or values are written or printed (the pages are PHI); with --save-raw the raw Textract JSON is kept under
analysis/data/textract_raw/ (git-ignored) for local debugging only.
Usage: python analysis/textract/run_textract.py [--limit 20] [--no-queries] [--save-raw] --yes     (without --yes: plan and cost estimate only)
Posting fields searched (docs/DATAFLOW.md "Fields needed to post"): ICN, check / EFT number, payer, date of service, charge / allowed / paid
amounts, CPT / procedure codes, reason (CARC) codes, remark (RARC) codes, claim status. Deposit date, payment code / status / source,
payment method are NOT on the page (client defaults / deposit)."""
import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import aws_common as A  # noqa: E402

QUERIES = {  # alias -> question (max 30 per request)
    "icn": "What is the ICN, claim number or document control number?",
    "check_no": "What is the check number or EFT trace number?",
    "payer": "What is the payer or insurance company name?",
    "dos": "What is the date of service?",
    "charge": "What is the total billed or charge amount?",
    "allowed": "What is the allowed amount?",
    "paid": "What is the paid amount?",
    "cpt": "What are the procedure or CPT codes?",
    "reason": "What are the adjustment reason codes (CARC) such as CO45 or PR1?",
    "remark": "What are the remark codes (RARC) such as N130 or MA01?",
    "claim_status": "What is the claim status?",
}
RX = {
    "reason_tokens": re.compile(r"\b(?:CO|PR|OA|PI|CR)\s*-?\s*\d{1,3}\b"),
    "remark_tokens": re.compile(r"\b(?:N|MA)\s*-?\d{1,3}\b"),
    "cpt_tokens": re.compile(r"\b(?:\d{5}|[A-Z]\d{4})\b"),
    "amounts": re.compile(r"\$?\b\d{1,3}(?:,\d{3})*\.\d{2}\b"),
    "dates": re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b"),
}
LABELS = {
    "label_icn": re.compile(r"\b(ICN|DCN|TCN|claim\s*(?:number|no|#|id))\b", re.I),
    "label_check": re.compile(r"\b(check|eft|trace)\b", re.I),
}
PRICE_FORMS_TABLES, PRICE_QUERIES = 0.065, 0.015  # USD per page, approximate list prices: verify on the AWS pricing page


def analyze(tx, pdf_bytes, use_queries):
    kw = {"Document": {"Bytes": pdf_bytes}, "FeatureTypes": ["FORMS", "TABLES"] + (["QUERIES"] if use_queries else [])}
    if use_queries:
        kw["QueriesConfig"] = {"Queries": [{"Text": t, "Alias": k} for k, t in QUERIES.items()]}
    return tx.analyze_document(**kw)


def flags(resp, use_queries):
    blocks = resp.get("Blocks", [])
    byid = {b["Id"]: b for b in blocks}
    lines = [b.get("Text", "") for b in blocks if b["BlockType"] == "LINE"]
    text = "\n".join(lines)  # only used in memory for the regex counts below
    row = {"lines": len(lines), "tables": sum(b["BlockType"] == "TABLE" for b in blocks),
           "key_values": sum(b["BlockType"] == "KEY_VALUE_SET" and "KEY" in b.get("EntityTypes", []) for b in blocks)}
    for k, rx in RX.items():
        row[k] = len({m.group(0) for m in rx.finditer(text)})
    for k, rx in LABELS.items():
        row[k] = int(bool(rx.search(text)))
    if use_queries:
        for k in QUERIES:
            row[f"q_{k}_found"], row[f"q_{k}_conf"] = 0, 0.0
        for b in blocks:
            if b["BlockType"] != "QUERY":
                continue
            alias = b["Query"].get("Alias")
            best = 0.0
            for rel in b.get("Relationships", []):
                for rid in rel["Ids"]:
                    ans = byid.get(rid, {})
                    if ans.get("BlockType") == "QUERY_RESULT" and ans.get("Text", "").strip():
                        best = max(best, float(ans.get("Confidence", 0)))
            if best:
                row[f"q_{alias}_found"], row[f"q_{alias}_conf"] = 1, round(best, 1)
    return row


def _text(block, byid):
    words = []
    for rel in block.get("Relationships", []):
        if rel["Type"] == "CHILD":
            for i in rel["Ids"]:
                c = byid.get(i, {})
                if c.get("BlockType") == "WORD":
                    words.append(c.get("Text", ""))
                elif c.get("BlockType") == "SELECTION_ELEMENT":
                    words.append(c.get("SelectionStatus", ""))
    return " ".join(words)


def extract_values(resp):
    """EXACT extracted content (PHI): query answers, form key/values, table cells, lines. Written to local git-ignored files only."""
    blocks = resp.get("Blocks", [])
    byid = {b["Id"]: b for b in blocks}
    out = {"queries": [], "key_values": [], "tables": [], "lines": [b.get("Text", "") for b in blocks if b["BlockType"] == "LINE"]}
    for b in blocks:
        if b["BlockType"] == "QUERY":
            for rel in b.get("Relationships", []):
                for rid in rel["Ids"]:
                    ans = byid.get(rid, {})
                    if ans.get("BlockType") == "QUERY_RESULT":
                        out["queries"].append({"alias": b["Query"].get("Alias"), "question": b["Query"].get("Text"), "answer": ans.get("Text", ""),
                                               "confidence": round(float(ans.get("Confidence", 0)), 1)})
        elif b["BlockType"] == "KEY_VALUE_SET" and "KEY" in b.get("EntityTypes", []):
            val = ""
            for rel in b.get("Relationships", []):
                if rel["Type"] == "VALUE":
                    val = " ".join(_text(byid[i], byid) for i in rel["Ids"] if i in byid)
            out["key_values"].append({"key": _text(b, byid), "value": val, "confidence": round(float(b.get("Confidence", 0)), 1)})
        elif b["BlockType"] == "TABLE":
            cells = {}
            for rel in b.get("Relationships", []):
                if rel["Type"] == "CHILD":
                    for i in rel["Ids"]:
                        c = byid.get(i, {})
                        if c.get("BlockType") == "CELL":
                            cells[(c["RowIndex"], c["ColumnIndex"])] = _text(c, byid)
            if cells:
                nr, nc = max(r for r, _ in cells), max(c for _, c in cells)
                out["tables"].append([[cells.get((r, c), "") for c in range(1, nc + 1)] for r in range(1, nr + 1)])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetched", default=str(A.ROOT / "analysis" / "data" / "s3_pages" / "_fetched.csv"))
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--no-queries", action="store_true", help="FORMS + TABLES only (cheaper), regex counts only")
    ap.add_argument("--save-raw", action="store_true")
    ap.add_argument("--extract-dir", default="textract_extract", help="folder under analysis/data for --extract output")
    ap.add_argument("--extract", action="store_true", help="write the EXACT extracted data (PHI) to analysis/data/textract_extract/ (git-ignored); nothing is printed")
    ap.add_argument("--yes", action="store_true", help="really call Textract (costs money)")
    a = ap.parse_args()
    if not Path(a.fetched).exists():
        sys.exit("no fetched pages: run analysis/textract/fetch_pages.py first")
    d = pd.read_csv(a.fetched)
    d = d[d.status == "ok"].head(a.limit)
    use_q = not a.no_queries
    est = len(d) * (PRICE_FORMS_TABLES + (PRICE_QUERIES if use_q else 0))
    print(f"{len(d)} pages, features FORMS+TABLES{'+QUERIES' if use_q else ''}, estimated cost about ${est:,.2f} (approximate list prices)")
    if not a.yes:
        print("dry run: add --yes to call Textract")
        return
    env = A.settings()
    tx = A.boto_session(env).client("textract")
    raw = A.ROOT / "analysis" / "data" / "textract_raw"
    rows, ext_rows = [], []
    for r in d.itertuples():
        base = {"license_key": r.license_key, "page_number": r.page_number, "icn_missing": r.icn_missing,
                "remark_present": r.remark_present, "reason_present": r.reason_present}
        try:
            resp = analyze(tx, Path(r.local_path).read_bytes(), use_q)
            if a.save_raw:
                raw.mkdir(parents=True, exist_ok=True)
                (raw / f"{r.license_key}_{r.page_number}_{abs(hash(r.local_path)) % 10**8}.json").write_text(json.dumps(resp), encoding="utf-8")
            if a.extract:
                ex = A.ROOT / "analysis" / "data" / a.extract_dir
                ex.mkdir(parents=True, exist_ok=True)
                vals = extract_values(resp)
                vals["page"] = {"license_key": int(r.license_key), "file_name": r.file_name, "page_number": int(r.page_number),
                                "icn_in_system": "no" if r.icn_missing else "yes"}
                (ex / f"{r.license_key}_p{int(r.page_number):05d}_{abs(hash(r.local_path)) % 10**6}.json").write_text(
                    json.dumps(vals, indent=1, ensure_ascii=False), encoding="utf-8")
                for q in vals["queries"]:
                    ext_rows.append({"license_key": r.license_key, "page_number": r.page_number, "icn_in_system": vals["page"]["icn_in_system"],
                                     "source": "query:" + str(q["alias"]), "name": q["question"], "value": q["answer"], "confidence": q["confidence"]})
                for kv in vals["key_values"]:
                    ext_rows.append({"license_key": r.license_key, "page_number": r.page_number, "icn_in_system": vals["page"]["icn_in_system"],
                                     "source": "form", "name": kv["key"], "value": kv["value"], "confidence": kv["confidence"]})
            rows.append({**base, "status": "ok", **flags(resp, use_q)})
        except Exception as e:  # noqa: BLE001
            rows.append({**base, "status": "error:" + getattr(e, "response", {}).get("Error", {}).get("Code", type(e).__name__)})
    if a.extract and ext_rows:
        ep = A.ROOT / "analysis" / "data" / a.extract_dir / "_extracted_fields.csv"
        pd.DataFrame(ext_rows).to_csv(ep, index=False, encoding="utf-8-sig")
        print(f"exact extracted data written to {ep.relative_to(A.ROOT)} (+ one JSON per page with lines and tables); contains PHI, git-ignored, not printed")
    out = A.ROOT / "analysis" / "results" / f"textract_fields_{dt.datetime.now():%Y%m%d_%H%M%S}.csv"
    res = pd.DataFrame(rows)
    res.to_csv(out, index=False)
    ok = res[res.status == "ok"]
    print(f"saved {out.relative_to(A.ROOT)}: {len(ok)} ok, {len(res) - len(ok)} failed")
    if ok.empty:
        return
    print("\nShare of pages where the field was found (queries answered / tokens present):")
    summ = {}
    for k in QUERIES:
        if f"q_{k}_found" in ok:
            summ[f"query {k}"] = ok[f"q_{k}_found"].mean()
    for k in ("reason_tokens", "remark_tokens", "cpt_tokens", "amounts", "dates", "label_icn", "label_check"):
        summ[k] = (ok[k] > 0).mean()
    print(pd.Series(summ).mul(100).round(1).to_string())
    if "q_icn_found" in ok:
        print("\nICN found by Textract, split by whether the system has an ICN for the page's visit:")
        print(ok.groupby("icn_missing").q_icn_found.agg(["size", "mean"]).rename(columns={"size": "pages", "mean": "share found"}).round(3).to_string())


if __name__ == "__main__":
    main()
