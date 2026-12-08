"""Auto-batch blocker report from the llm_visit_user_edits result CSV (HTRX or OTHER).
Usage: python analysis/autobatch_blockers_report.py <results csv>   (query: analysis/queries/llm_visit_user_edits.sql)
Every LLM-validated visit lands in exactly one bucket, first match wins."""
import sys

import pandas as pd

d = pd.read_csv(sys.argv[1])
L = d[d.llm_confirmed == "LLM validated"].copy()
L["gap"] = (L.icn_missing + L.reason_missing + L.carrier_missing + L.escalated) > 0
n_edit = L.manual_edits.astype(str)


def bucket(r):
    if r.placement == "AUTO BATCH":
        return "1 In an AUTO batch"
    if r.gap:
        return "2 Missing / blocked field (ICN, reason, carrier, escalated)"
    if r.assignee_type != "human":
        return "3 Fields complete, no person involved (not picked up: 90% rule / timing)"
    if str(r.manual_edits) == "0":
        return "4 Person assigned, no edit recorded"
    if r.reason_state == "changed":
        return "5c Person edited and changed the reason code"
    if str(r.manual_edits) == "1":
        return "5a Person made ONE edit, LLM reason code kept (light touch)"
    return "5b Person made 2+ edits, LLM reason code kept"


L["bucket"] = L.apply(bucket, axis=1)
T = L.visits.sum()
out = L.groupby("bucket").visits.sum().rename("visits").to_frame()
out["% of LLM validated"] = (100 * out.visits / T).round(1)
out["% of not in auto batch"] = (100 * out.visits / (T - out.visits.get("1 In an AUTO batch", 0))).round(1)
out.loc["1 In an AUTO batch", "% of not in auto batch"] = None
print(f"LLM validated visits: {T:,}\n")
print(out.to_string())

nb = L[L.placement != "AUTO BATCH"]
print("\nMissing / blocked fields among LLM validated, not in AUTO batch (a visit can have several):")
for c in ("icn_missing", "reason_missing", "carrier_missing", "escalated"):
    v = nb[nb[c] == 1].visits.sum()
    print(f"  {c:16s} {v:>7,}  {100 * v / nb.visits.sum():.1f}%")

s = L[(L.sys_initial == 1) & (L.placement != "AUTO BATCH")].copy()
s["edited"] = s.manual_edits.astype(str) != "0"
print(f"\nWhat people add (LLM did the initial validation, not auto batched, {s.visits.sum():,} visits): share with the field filled")
rows = []
for name, c in (("ICN", "icn_missing"), ("payment code", "payment_missing"), ("remark code(s)", "remark_missing")):
    r = {"field": name}
    for e, lab in ((False, "no person edit"), (True, "person edited")):
        x = s[s.edited == e]
        r[lab] = f"{100 * (1 - x[x[c] == 1].visits.sum() / x.visits.sum()):.1f}%"
    rows.append(r)
print(pd.DataFrame(rows).to_string(index=False))
ed = s[s.edited]
print(f"\nPerson-edited visits: {ed.visits.sum():,}; edit events 1 / 2 / 3+ = "
      + " / ".join(f"{100 * ed[ed.manual_edits.astype(str) == k].visits.sum() / ed.visits.sum():.1f}%" for k in ("1", "2", "3+"))
      + f"; reason code changed {100 * ed[ed.reason_state == 'changed'].visits.sum() / ed.visits.sum():.1f}%")

print("\nBy client (share of LLM validated visits):")
cl = L.pivot_table(index="license_key", columns="bucket", values="visits", aggfunc="sum", fill_value=0)
cl.columns = [c.split(" ")[0] for c in cl.columns]
cl.insert(0, "visits", cl.sum(axis=1))
print((cl.div(cl.visits, axis=0).mul(100).round(1).assign(visits=cl.visits)).to_string())
