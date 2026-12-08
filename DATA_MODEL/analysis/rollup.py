"""Shared, pure-pandas rollup used by etl.py (--rollup) and the dashboard. No database access.

Rules enforced here (so every consumer gets the same numbers):
  * counts are summed; rates are recomputed from the summed numerator/denominator (never averaged);
  * multi-code truths are order-insensitive: 'CO234,CO16' and 'CO16,CO234' are merged into 'CO16,CO234'
    (codes split on ',', trimmed, upper-cased, de-duplicated, sorted) before grouping;
  * distinct counts (registry `sum_across`) are returned only when the grouping keeps them valid.
"""
import pandas as pd


def canon_codes(s):
    """Canonical order-insensitive form of a (possibly multi-code) reason code string."""
    if not isinstance(s, str) or "," not in s:
        return s.strip().upper() if isinstance(s, str) else s
    return ",".join(sorted({c.strip().upper() for c in s.split(",") if c.strip()}))


def rollup(df, cfg, by):
    """Group `df` by `by` (list of columns; [] = grand total). Returns (frame, skipped_columns)."""
    keys = cfg["keys"]
    if "reason_code" in df.columns:
        uniq = df["reason_code"].unique()
        df = df.assign(reason_code=df["reason_code"].map({u: canon_codes(u) for u in uniq}))
    num = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c]) and c not in keys]
    dropped, allowed = set(keys) - set(by), cfg.get("sum_across", {})
    skipped = [c for c in num if c in allowed and not dropped <= set(allowed[c])]
    num = [c for c in num if c not in skipped]
    g = df.groupby(by)[num].sum().reset_index() if by else df[num].sum().to_frame().T
    for rate, (n, d) in cfg.get("rates", {}).items():
        g[rate] = (100 * g[n] / g[d].where(g[d] > 0)).round(2)
    return g, skipped
