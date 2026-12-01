"""Loading denied claims for the knowledge graph. Paid claims are excluded here, as a rule."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

SRC = Path(__file__).resolve().parent.parent
DEFAULT_DB = SRC / 'data' / 'claims_database.db'
CARC_REFERENCE = SRC / 'data' / 'synthetic' / 'carc_reference.csv'
COLUMNS = ('carrier_name, provider_id, diagnosis_code, subscriber_state, service_date, denial_reason, denial_category')


def load_denied(client_id: str = 'default', db_path=None, states: list[str] | None = None,
                top_states: int | None = None) -> pd.DataFrame:
    """Denied claims of one client, sorted by service date. A claim flagged PAID is never returned.

    states / top_states pick hospitals out of a client: each subscriber state is one hospital.
    """
    con = sqlite3.connect(str(db_path or DEFAULT_DB))
    try:
        df = pd.read_sql(f"select {COLUMNS} from claims where client_id=? and denial_status='DENIED'", con, params=(client_id,))
    finally:
        con.close()
    df['service_date'] = pd.to_datetime(df.service_date)
    if top_states:
        states = df.subscriber_state.value_counts().index[:top_states].tolist()
    if states:
        df = df[df.subscriber_state.isin(states)]
    return df.sort_values('service_date', kind='stable').reset_index(drop=True)


def load_carc_descriptions(path=None) -> dict[str, str]:
    p = Path(path or CARC_REFERENCE)
    if not p.exists():
        return {}
    ref = pd.read_csv(p)
    return dict(zip(ref['reason'].astype(str), ref['x12_description'].astype(str)))


def split_by_time(n: int, train: float = 0.7, val: float = 0.1) -> tuple[slice, slice, slice]:
    a, b = int(train * n), int((train + val) * n)
    return slice(0, a), slice(a, b), slice(b, n)
