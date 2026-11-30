"""
Results store: every training / experiment result goes into the local database
(same SQLite file as the claims) and is mirrored to parquet in data/results/.
The dashboard reads only from here, so nothing has to be re-run to view or
report results.

Tables
------
exp_runs          one row per run (train / baseline / fl / ablation)
exp_metrics       long format: run_id, scope, client_id, round, metric, value
exp_class_metrics per-class precision / recall / F1 / support
exp_confusion     confusion matrix cells (true, pred, count)
exp_timings       step durations in seconds
cache_<name>      reusable aggregate frames (see save_frame / load_frame)
"""
import json
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional

import numpy as np
import pandas as pd
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support

logger = logging.getLogger(__name__)

RESULTS_DIR = Path(__file__).resolve().parent.parent / 'data' / 'results'


def _engine():
    from database.database import db_manager
    return db_manager.engine


def _mirror(table: str) -> None:
    """Write the full table to parquet so it can be reloaded without the DB."""
    try:
        df = pd.read_sql_table(table, _engine())
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        df.to_parquet(RESULTS_DIR / f'{table}.parquet', index=False)
    except Exception as exc:
        logger.warning(f"Parquet mirror of {table} failed: {exc}")


def _append(table: str, df: pd.DataFrame) -> None:
    if df is None or df.empty:
        return
    df.to_sql(table, _engine(), if_exists='append', index=False, chunksize=2000)
    _mirror(table)


def load(table: str, **filters) -> pd.DataFrame:
    """Read a table from the DB (falls back to parquet); equality filters optional."""
    try:
        df = pd.read_sql_table(table, _engine())
    except Exception:
        p = RESULTS_DIR / f'{table}.parquet'
        df = pd.read_parquet(p) if p.exists() else pd.DataFrame()
    for col, val in filters.items():
        if val is not None and col in df.columns:
            df = df[df[col] == val]
    return df.reset_index(drop=True)


# ---------------------------------------------------------------- runs
def new_run(kind: str, client_id: str = None, config: Dict = None, notes: str = '') -> str:
    run_id = f"{kind}_{client_id or 'all'}_{datetime.now():%Y%m%d_%H%M%S}"
    _append('exp_runs', pd.DataFrame([{
        'run_id': run_id, 'kind': kind, 'client_id': client_id,
        'started_at': datetime.now().isoformat(timespec='seconds'),
        'finished_at': None, 'seconds': None, 'status': 'running',
        'config': json.dumps(config or {}, default=str), 'notes': notes,
    }]))
    return run_id


def finish_run(run_id: str, started: float, status: str = 'done') -> None:
    """Update the run row (small table, rewrite is fine)."""
    runs = load('exp_runs')
    m = runs['run_id'] == run_id
    runs.loc[m, ['finished_at', 'seconds', 'status']] = [
        datetime.now().isoformat(timespec='seconds'), round(time.time() - started, 1), status]
    runs.to_sql('exp_runs', _engine(), if_exists='replace', index=False)
    _mirror('exp_runs')


# ------------------------------------------------------------- results
def log_metrics(run_id: str, metrics: Dict, scope: str = 'test',
                client_id: str = None, round: Optional[int] = None) -> None:
    rows = [{'run_id': run_id, 'scope': scope, 'client_id': client_id,
             'round': round, 'metric': k, 'value': float(v)}
            for k, v in metrics.items()
            if isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, bool)]
    df = pd.DataFrame(rows)
    if not df.empty:
        df['round'] = df['round'].astype('Int64')  # keeps an INTEGER column even when all null
    _append('exp_metrics', df)


def log_predictions(run_id: str, y_true, y_pred, class_names, scope: str = 'test',
                    client_id: str = None) -> None:
    """Store per-class metrics and the confusion matrix from label arrays."""
    y_true = np.asarray(y_true)
    y_pred = np.asarray(y_pred)
    labels = sorted(set(y_true) | set(y_pred))
    names = [str(class_names[i]) if class_names is not None and i < len(class_names) else str(i)
             for i in labels]
    p, r, f, s = precision_recall_fscore_support(y_true, y_pred, labels=labels, zero_division=0)
    _append('exp_class_metrics', pd.DataFrame({
        'run_id': run_id, 'scope': scope, 'client_id': client_id, 'class_name': names,
        'precision': p, 'recall': r, 'f1': f, 'support': s}))
    cm = confusion_matrix(y_true, y_pred, labels=labels)
    ii, jj = np.nonzero(cm)
    _append('exp_confusion', pd.DataFrame({
        'run_id': run_id, 'scope': scope, 'client_id': client_id,
        'true_class': [names[i] for i in ii], 'pred_class': [names[j] for j in jj],
        'count': cm[ii, jj]}))


def log_timing(run_id: str, step: str, seconds: float) -> None:
    _append('exp_timings', pd.DataFrame([{'run_id': run_id, 'step': step,
                                          'seconds': round(float(seconds), 1)}]))


# --------------------------------------------------------- reusable frames
def save_frame(name: str, df: pd.DataFrame) -> None:
    """Cache an aggregate frame in the DB and as parquet (replaces previous)."""
    df.to_sql(f'cache_{name}', _engine(), if_exists='replace', index=False)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    df.to_parquet(RESULTS_DIR / f'cache_{name}.parquet', index=False)


def load_frame(name: str) -> Optional[pd.DataFrame]:
    try:
        return pd.read_sql_table(f'cache_{name}', _engine())
    except Exception:
        p = RESULTS_DIR / f'cache_{name}.parquet'
        return pd.read_parquet(p) if p.exists() else None


def refresh_claim_aggregates(client_id: str) -> None:
    """Pre-compute the dashboard's claim summaries once and store them."""
    q = ("SELECT carrier_name, denial_status, denial_category, denial_reason, "
         "subscriber_state, strftime('%Y-%m', service_date) AS month, "
         "COUNT(*) AS n, SUM(claim_amount) AS amount, SUM(paid_amount) AS paid "
         "FROM claims WHERE client_id = :c GROUP BY 1,2,3,4,5,6")
    from sqlalchemy import text
    with _engine().connect() as conn:
        df = pd.read_sql(text(q), conn, params={'c': client_id})
    df.insert(0, 'client_id', client_id)
    old = load_frame('claim_summary')
    if old is not None and 'client_id' in old.columns:
        df = pd.concat([old[old['client_id'] != client_id], df], ignore_index=True)
    save_frame('claim_summary', df)
