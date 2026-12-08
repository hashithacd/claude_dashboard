"""Compare Textract's page extraction with what the system holds (the FINAL validated value = proxy for the truth) and with what the LLM
identified, per field. Output: aggregate rates only (analysis/results/textract_vs_llm_<ts>.csv + printed table). No patient value is printed.
Truth proxy = the stored value after the person validated / edited the visit, so errors the person did not fix are not seen.
Sources and guardrails:
  * ICN: Textract ICN candidate vs stored ICN through `icn = '<literal>'` match counts (exception approved 2026-11-09, aggregate-only, 60 literals per query).
  * Reason / remark codes: Textract code tokens vs `page_visits.reason_code` / `remark_codes_list` (final) and `llm_identified_reason_code` /
    `llm_identified_remark_code` (the LLM), as per-page sets (GROUP_CONCAT, codes are not PHI).
  * Billed amount: Textract charge answer vs `page_visits.charge_amount`.
  * LLM correction rates for ALL tracked fields: share of LLM-validated visits where a person changed the field (dataset llm_edit_funnel; audit log
    field names only). The LLM's initial ICN / check number VALUES are not readable (`data_value`, `check_number` denied), so this is its accuracy proxy.
Usage: python analysis/textract/compare_values.py [--dir textract_extract_200] [--schema sgh-ocr-correspondence-htrx]"""
import argparse
import datetime as dt
import glob
import json
import re
import subprocess
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / ".claude" / "skills" / "data-analysis" / "scripts" / "run_query.py"
CARC = re.compile(r"\b(?:CO|PR|OA|PI|CR)\s*-?\s*(\d{1,3})\b", re.I)
RARC = re.compile(r"\b(N|MA)\s*-?\s*(\d{1,3})\b", re.I)
ICN_SAFE = re.compile(r"^[A-Za-z0-9._/#\- ]{3,40}$")
ICN_KEY = re.compile(r"\b(icn|dcn|tcn|claim\s*(?:number|no|#|id)|document control)", re.I)


def lit(s):
    return "'" + str(s).replace("\\", "\\\\").replace("'", "''") + "'"


def run_sql(sql, name):
    r = subprocess.run([sys.executable, str(RUNNER), "--sql", sql, "--name", name, "--show", "5000", "--max-rows", "5000", "--timeout", "300"],
                       capture_output=True, text=True, cwd=ROOT)
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith("|")]
    if len(lines) < 2:
        sys.exit(f"{name} failed: " + (r.stdout + r.stderr)[-400:])
    head = [c.strip() for c in lines[0].strip("|").split("|")]
    rows = [[c.strip() for c in ln.strip("|").split("|")] for ln in lines[2:]]
    return pd.DataFrame(rows, columns=head)


def codes(text, rx, norm):
    return {norm(m) for m in rx.finditer(text or "")}


def split_codes(s):
    return {c.strip().upper().replace("-", "") for c in re.split(r"[,;|\s]+", str(s or "")) if c.strip() and c.strip() not in ("-", "None")}


def num(s):
    try:
        return round(float(re.sub(r"[^0-9.]", "", str(s))), 2)
    except ValueError:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="textract_extract_200")
    ap.add_argument("--schema", default="sgh-ocr-correspondence-htrx")
    a = ap.parse_args()
    files = sorted(glob.glob(str(ROOT / "analysis" / "data" / a.dir / "*_p*.json")))
    if not files:
        sys.exit("no extracted pages")
    pages = {}
    for f in files:
        v = json.loads(Path(f).read_text(encoding="utf-8"))
        pg = v["page"]
        key = (int(pg["license_key"]), pg["file_name"], int(pg["page_number"]))
        text = "\n".join(v.get("lines", []))
        ans = {q["alias"]: q["answer"] for q in v.get("queries", []) if q.get("answer", "").strip()}
        icn = ans.get("icn")
        if not icn:
            icn = next((kv["value"].strip() for kv in v.get("key_values", []) if ICN_KEY.search(kv.get("key", "")) and kv.get("value", "").strip()), None)
        pages[key] = {"icn": icn.strip() if icn else None, "carc": codes(text, CARC, lambda m: ("CO" if m.group(0).upper().startswith("CO") else m.group(0)[:2].upper()) + m.group(1)),
                      "rarc": codes(text, RARC, lambda m: m.group(1).upper() + m.group(2)), "charge": num(ans.get("charge")), "paid": num(ans.get("paid"))}
    keys = list(pages)
    sch = f"`{a.schema}`"
    # ---- (A) ICN match counts, 25 pages (<= 50 literals) per query
    icn_rows = []
    for b in range(0, len(keys), 25):
        sel = []
        for i, k in enumerate(keys[b:b + 25], b):
            c = pages[k]["icn"]
            ok = bool(c) and bool(ICN_SAFE.match(c))
            comp = re.sub(r"[ -]", "", c) if ok else None
            m1 = f"SUM(t.icn = {lit(c)})" if ok else "NULL"
            m2 = f"SUM(t.icn = {lit(comp)})" if ok and comp != c and ICN_SAFE.match(comp) else "NULL"
            sel.append(f"SELECT {i} AS idx, COUNT(*) AS visits, SUM(CASE WHEN t.icn IS NULL OR t.icn = '' OR t.icn = 'null' THEN 0 ELSE 1 END) AS has_icn, "
                       f"{m1} AS m_raw, {m2} AS m_compact FROM {sch}.`ocr_mf_transaction_summary` t WHERE t.license_key = {k[0]} AND t.file_name = {lit(k[1])} "
                       f"AND t.page_number = {k[2]} AND t.is_validated = 1")
        icn_rows.append(run_sql(" UNION ALL ".join(sel), "textract_icn_match"))
    icn = pd.concat(icn_rows).astype({"idx": int}).set_index("idx")
    # ---- (B) code sets and amounts per page (final and LLM)
    cond = " OR ".join(f"(p.license_key = {k[0]} AND p.file_name = {lit(k[1])} AND p.page_number = {k[2]})" for k in keys)
    code_rows = []
    for b in range(0, len(keys), 100):
        cond = " OR ".join(f"(p.license_key = {k[0]} AND p.file_name = {lit(k[1])} AND p.page_number = {k[2]})" for k in keys[b:b + 100])
        code_rows.append(run_sql(
            "SELECT p.license_key, p.file_name, p.page_number, COUNT(*) AS visits, GROUP_CONCAT(DISTINCT v.reason_code) AS final_reason, "
            "GROUP_CONCAT(DISTINCT v.llm_identified_reason_code) AS llm_reason, GROUP_CONCAT(DISTINCT v.remark_codes_list) AS final_remark, "
            "GROUP_CONCAT(DISTINCT v.llm_identified_remark_code) AS llm_remark, GROUP_CONCAT(DISTINCT v.charge_amount) AS charges "
            f"FROM {sch}.`ocr_mf_page_visits` v JOIN {sch}.`ocr_mf_pdf_pages` p ON p.auto_id = v.page_id "
            f"WHERE v.is_validated = 1 AND ({cond}) GROUP BY p.license_key, p.file_name, p.page_number", "textract_code_sets"))
    cs = pd.concat(code_rows)
    cs["k"] = list(zip(cs.license_key.astype(int), cs.file_name, cs.page_number.astype(int)))
    cs = {r["k"]: r for r in cs.to_dict("records")}

    # ---- metrics
    out = []

    def setmetrics(field, T_of, F_col, L_col):
        tp_t = fn_t = fp_t = tp_l = fn_l = fp_l = pages_n = pg_t = pg_l = 0
        for k in keys:
            if k not in cs:
                continue
            F = split_codes(cs[k][F_col])
            if not F:
                continue
            T, L = T_of(pages[k]), split_codes(cs[k][L_col]) if L_col else set()
            pages_n += 1
            tp_t += len(T & F); fn_t += len(F - T); fp_t += len(T - F)
            tp_l += len(L & F); fn_l += len(F - L); fp_l += len(L - F)
            pg_t += F <= T and bool(T)
            pg_l += F <= L and bool(L)
        rec = lambda tp, fn: tp / (tp + fn) if tp + fn else float("nan")  # noqa: E731
        pre = lambda tp, fp: tp / (tp + fp) if tp + fp else float("nan")  # noqa: E731
        out.append({"field": field, "pages compared": pages_n,
                    "Textract recall": rec(tp_t, fn_t), "Textract precision": pre(tp_t, fp_t), "Textract all final codes found (pages)": pg_t / pages_n if pages_n else float("nan"),
                    "LLM recall": rec(tp_l, fn_l), "LLM precision": pre(tp_l, fp_l), "LLM all final codes found (pages)": pg_l / pages_n if pages_n else float("nan")})

    norm = lambda s: {c for c in s}  # noqa: E731
    setmetrics("reason codes (CARC)", lambda p: {c for c in p["carc"]}, "final_reason", "llm_reason")
    setmetrics("remark codes (RARC)", lambda p: {c for c in p["rarc"]}, "final_remark", "llm_remark")
    # ICN
    has = icn[icn.has_icn.astype(float) > 0]
    cand = [i for i in has.index if pages[keys[i]]["icn"]]
    hit = sum(1 for i in cand if float(icn.loc[i, "m_raw"] or 0) > 0 or float(icn.loc[i, "m_compact"] or 0) > 0)
    out.append({"field": "ICN (Textract vs stored)", "pages compared": len(has), "Textract recall": hit / len(has) if len(has) else float("nan"),
                "Textract precision": hit / len(cand) if cand else float("nan"), "Textract all final codes found (pages)": float("nan"),
                "LLM recall": float("nan"), "LLM precision": float("nan"), "LLM all final codes found (pages)": float("nan")})
    # billed amount
    ok = tot = 0
    for k in keys:
        if k in cs and pages[k]["charge"] is not None:
            tot += 1
            ok += pages[k]["charge"] in {num(c) for c in str(cs[k]["charges"]).split(",")}
    out.append({"field": "billed amount (Textract vs stored)", "pages compared": tot, "Textract recall": ok / tot if tot else float("nan"),
                "Textract precision": float("nan"), "Textract all final codes found (pages)": float("nan"),
                "LLM recall": float("nan"), "LLM precision": float("nan"), "LLM all final codes found (pages)": float("nan")})
    res = pd.DataFrame(out)
    sidecar = {"pages sampled": len(keys), "pages with a Textract ICN candidate": sum(bool(p["icn"]) for p in pages.values()),
               "pages with system ICN": int(len(has)), "pages with a billed-amount answer": sum(p["charge"] is not None for p in pages.values())}
    pd.set_option("display.width", 220)
    print(json.dumps(sidecar))
    print(res.round(3).to_string(index=False))
    # ---- LLM correction rate for every tracked field
    fp = ROOT / "analysis" / "data" / "llm_edit_funnel.parquet"
    if fp.exists():
        d = pd.read_parquet(fp)
        d = d[d.converted_date >= "2026-09-08"]
        n = d.visits.sum()
        corr = {c[2:]: 100 * d[c].sum() / n for c in d.columns if c.startswith("f_") and d[c].sum() > 0}
        init = {c[2:]: 100 * d[c].sum() / n for c in d.columns if c.startswith("i_")}
        lt = pd.DataFrame({"LLM log carries field %": pd.Series(init), "person changed field % of LLM-validated visits": pd.Series(corr)}).round(1)
        print(f"\nLLM-validated visits {int(n):,}: how often the LLM's value had to be added or changed by a person")
        print(lt.sort_values("person changed field % of LLM-validated visits", ascending=False).to_string())
        lt.to_csv(ROOT / "analysis" / "results" / f"llm_correction_rates_{dt.datetime.now():%Y%m%d_%H%M%S}.csv")
    res.to_csv(ROOT / "analysis" / "results" / f"textract_vs_llm_{dt.datetime.now():%Y%m%d_%H%M%S}.csv", index=False)


if __name__ == "__main__":
    main()
