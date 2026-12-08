"""LLM validated -> user edited -> posted, and what the edits contain. Input: llm_visit_edit_breakdown result CSV.
Usage: python analysis/llm_edit_funnel_report.py <csv>"""
import sys

import pandas as pd

d = pd.read_csv(sys.argv[1])
L = d[d.llm_confirmed == "LLM validated"].copy()
L["edited"] = L.manual_edits.astype(str) != "0"
P = L[L.posted == 1]


def pct(a, b):
    return f"{100 * a / b:.1f}%" if b else "n/a"


V = lambda f: int(f.visits.sum())  # noqa: E731
print(f"LLM validated visits {V(L):,} | posted {V(P):,} ({pct(V(P), V(L))}) | not posted {V(L) - V(P):,}\n")
print("== Posted LLM-validated visits")
same = P[(~P.edited) & (P.reason_state != "changed")]
ed = P[P.edited]
print(f"  posted exactly as the LLM validated it (no person edit, reason = LLM): {V(same):,} ({pct(V(same), V(P))})"
      f"  [of which in an AUTO batch {V(same[same.placement == 'AUTO BATCH']):,}]")
print(f"  person edited, then posted:                                            {V(ed):,} ({pct(V(ed), V(P))})")
print(f"  (no log match / system entry missing, not classifiable: {V(P[(P.audit_found == 0)]):,})\n")
print(f"== What the {V(ed):,} edited-and-posted visits show (not exclusive; a visit can be in several)")
rows = {
    "reason code changed vs LLM": ed.reason_state == "changed",
    "ever escalated (escalation batch / category / flag)": ed.ever_escalated == 1,
    "remark code present at the end (LLM never gives one)": ed.remark_present == 1,
    "payment code present at the end (LLM never gives one)": ed.payment_present == 1,
    "ICN present at the end": ed.icn_present == 1,
    "2+ person edit events (re-validated by the person)": ed.manual_edits.astype(str) != "1",
    "LLM validated it 2+ times (system re-validation)": ed.sys_validations == "2+",
    "person did the initial validation (LLM did not)": ed.human_initial == 1,
}
for k, m in rows.items():
    print(f"  {k:56s} {V(ed[m]):>7,}  {pct(V(ed[m]), V(ed))}")
print("\n== Same visits, exclusive (first match wins)")
def cls(r):
    if r.reason_state == "changed":
        return "1 reason code changed"
    if r.ever_escalated == 1:
        return "2 escalated at some point"
    if r.remark_present == 1:
        return "3 remark code added"
    if str(r.manual_edits) != "1" or r.sys_validations == "2+":
        return "4 re-validated (2+ edits or 2+ system validations)"
    return "5 one save, nothing else detectable (payment defaults, ICN, other fields)"
ed = ed.assign(c=ed.apply(cls, axis=1))
t = ed.groupby("c").visits.sum().to_frame("visits")
t["% of edited"] = (100 * t.visits / t.visits.sum()).round(1)
t["% of posted LLM-validated"] = (100 * t.visits / V(P)).round(1)
print(t.to_string())
nb = P[~P.edited & (P.reason_state != "changed")]
print(f"\nICN check: ICN present at the end, untouched posted visits {pct(V(nb[nb.icn_present == 1]), V(nb))}, edited {pct(V(ed[ed.icn_present == 1]), V(ed))}")
