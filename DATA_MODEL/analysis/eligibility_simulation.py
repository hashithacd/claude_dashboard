"""Simulate weekly auto-batch eligibility rules on posted visits (dataset llm_reason_code_success_daily[_other]).
For each week W: combinations (client, carrier, true reason) are judged on the 30 days before W, then W's visits are matched.
Usage: python analysis/eligibility_simulation.py [HTRX|OTHER]"""
import sys
from pathlib import Path

import pandas as pd

src = (sys.argv[1] if len(sys.argv) > 1 else "HTRX").upper()
d = pd.read_parquet(Path(__file__).parent / "data" / f"llm_reason_code_success_daily{'_other' if src == 'OTHER' else ''}.parquet")
d = d[d.converted_date >= "2026-09-01"].copy()
d["coded"] = d.llm_success + d.llm_different_code
d["week"] = d.converted_date.dt.to_period("W").dt.start_time
K = ["license_key", "carrier_code", "reason_code"]
RULES = {  # name -> (accuracy numerator/denominator basis, min coded/posted volume)
    "A today: no-code = miss, no min volume": ("posted", 1),
    "B no-code excluded from accuracy": ("coded", 1),
    "C = B + min 5 coded visits": ("coded", 5),
    "D = B + min 10 coded visits": ("coded", 10),
}
weeks = [w for w in sorted(d.week.unique()) if w >= pd.Timestamp("2026-10-05") and w + pd.Timedelta(days=6) <= d.converted_date.max()]
rows = []
for w in weeks:
    hist = d[(d.converted_date >= w - pd.Timedelta(days=30)) & (d.converted_date < w)].groupby(K)[["posted_visits", "coded", "llm_success"]].sum()
    cur = d[d.week == w].groupby(K)[["posted_visits", "llm_success", "llm_different_code", "llm_no_code"]].sum()
    for name, (basis, vmin) in RULES.items():
        den = hist.posted_visits if basis == "posted" else hist.coded
        ok = hist[(den >= vmin) & (hist.llm_success >= 0.9 * den)].index
        e = cur[cur.index.isin(ok)]
        rows.append(dict(week=w, rule=name, posted=cur.posted_visits.sum(), covered=e.posted_visits.sum(),
                         right=e.llm_success.sum(), wrong=e.llm_different_code.sum(), combos=len(ok)))
r = pd.DataFrame(rows)
t = r.groupby("rule")[["posted", "covered", "right", "wrong", "combos"]].sum()
t["combos"] = r.groupby("rule").combos.mean().round(0)
t["auto-batchable correct %"] = (100 * t.right / t.posted).round(1)
t["batched with wrong code %"] = (100 * t.wrong / t.posted).round(1)
t["wrong share of batched %"] = (100 * t.wrong / (t.right + t.wrong)).round(1)
print(f"{src}: weeks {weeks[0].date()} .. {weeks[-1].date()}, {t.posted.iloc[0]:,} posted visits\n")
print(t[["combos", "right", "wrong", "auto-batchable correct %", "batched with wrong code %", "wrong share of batched %"]].to_string())
