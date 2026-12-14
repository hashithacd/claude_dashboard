"""Single entry point for a fresh clone.

    python run.py check     verify Python packages and the input file
    python run.py load      load the input file into the local database
    python run.py kg        knowledge-graph evaluations (the final method)
    python run.py train     train the earlier carrier-clustered models
    python run.py test      run the unit tests of the knowledge-graph package
    python run.py app       start the Streamlit app
    python run.py all       check, load, kg and train

Input: put the claims in data/input/. Either fill data/input/claims_input.csv
(header already in place) or drop the raw extract there as .xlsx or .csv with its
own column names (case_id, dos, insurance_name, patientState, doctor_profile,
denial, primary_dx, action, ...); the loader maps them. --data-file overrides the
search. Use --client-id to keep several data sets apart.
"""
import argparse
import importlib
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
INPUT_DIR = HERE / 'data' / 'input'
TEMPLATE = INPUT_DIR / 'claims_input.csv'
RESULTS = HERE / 'data' / 'results'
# Raw extract column names and the names the database uses (same mapping as the loader).
RAW_TO_DB = {'case_id': 'claim_id', 'client_key': 'subscriber_id', 'insurance_name': 'carrier_name',
             'dos': 'service_date', 'action': 'denial_category', 'primary_dx': 'diagnosis_code',
             'patientState': 'subscriber_state', 'doctor_profile': 'provider_id', 'denial': 'denial_reason'}
NEEDED = ['claim_id', 'carrier_name', 'provider_id', 'diagnosis_code', 'service_date']
NEEDED_KG = ['denial_reason', 'denial_category', 'subscriber_state']
ENV = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1')  # Windows consoles default to cp1252
PACKAGES = ['numpy', 'pandas', 'sklearn', 'xgboost', 'lightgbm', 'tensorflow', 'sqlalchemy', 'streamlit',
            'plotly', 'networkx', 'scipy', 'pyarrow', 'openpyxl']


def prepare_dirs():
    for d in ['data/input', 'data/raw', 'data/processed', 'data/models', 'data/results', 'logs']:
        (HERE / d).mkdir(parents=True, exist_ok=True)


def find_input(explicit=None):
    """The file to load: --data-file, else a filled template, else the newest .xlsx/.csv in data/input/."""
    if explicit:
        return Path(explicit).resolve()
    if TEMPLATE.exists() and sum(1 for _ in open(TEMPLATE, encoding='utf-8')) > 1:
        return TEMPLATE
    files = [p for p in INPUT_DIR.glob('*') if p.suffix.lower() in ('.xlsx', '.xls', '.csv') and p != TEMPLATE
             and not p.name.startswith('~$')]
    return max(files, key=lambda p: p.stat().st_mtime) if files else TEMPLATE


def read_head(path):
    import pandas as pd
    if path.suffix.lower() in ('.xlsx', '.xls'):
        return pd.read_excel(path, nrows=5)
    return pd.read_csv(path, nrows=5)


def check(data_file=None, strict=True):
    prepare_dirs()
    missing = []
    for p in PACKAGES:
        try:
            importlib.import_module(p)
        except ImportError:
            missing.append(p)
    if missing:
        print('Missing packages:', ', '.join(missing), '\nRun: pip install -r requirements.txt')
        return None
    path = find_input(data_file)
    if not path.exists():
        print('Input file not found:', path)
        return None
    cols = {RAW_TO_DB.get(c, c) for c in read_head(path).columns}
    absent = [c for c in NEEDED if c not in cols]
    if absent:
        print(f'{path.name} lacks required columns (or their raw-extract names):', ', '.join(absent))
        return None
    if path == TEMPLATE and sum(1 for _ in open(TEMPLATE, encoding='utf-8')) <= 1:
        print('No data yet. Fill', TEMPLATE, 'or put the extract (.xlsx/.csv) in', INPUT_DIR)
        return path if not strict else None
    kg_absent = [c for c in NEEDED_KG if c not in cols]
    if kg_absent:
        print('Note: the knowledge-graph step needs', ', '.join(kg_absent), '- it will be skipped.')
    print(f'OK: input file {path.relative_to(HERE) if path.is_relative_to(HERE) else path}')
    return path


def app_cmd(*args):
    print('>', 'python app.py', ' '.join(args), flush=True)
    return subprocess.call([sys.executable, str(HERE / 'app.py'), *args], cwd=HERE, env=ENV)


def has_kg_columns(path):
    cols = {RAW_TO_DB.get(c, c) for c in read_head(path).columns}
    return all(c in cols for c in NEEDED_KG)


def kg(client_id, top_states):
    RESULTS.mkdir(parents=True, exist_ok=True)
    for cmd in ('kg-evaluate', 'kg-federated', 'kg-conformal'):
        out = RESULTS / f"{client_id}_{cmd.replace('-', '_')}.json"
        rc = app_cmd(cmd, '--client-id', client_id, '--top-states', str(top_states), '--out', str(out))
        if rc:
            return rc
    print('Knowledge-graph results written to', RESULTS)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=['check', 'load', 'kg', 'train', 'test', 'app', 'all'])
    ap.add_argument('--client-id', default='default')
    ap.add_argument('--data-file', default=None, help='File to load (default: search data/input/)')
    ap.add_argument('--top-states', type=int, default=5, help='Subscriber states used as hospitals in the kg step')
    a = ap.parse_args()
    prepare_dirs()
    if a.command == 'app':
        return subprocess.call([sys.executable, '-m', 'streamlit', 'run', 'streamlit_app.py'], cwd=HERE, env=ENV)
    if a.command == 'test':
        return subprocess.call([sys.executable, '-m', 'pytest', '-q', 'knowledge_graph/tests'], cwd=HERE, env=ENV)
    if a.command == 'kg':
        return kg(a.client_id, a.top_states)
    if a.command == 'train':
        return app_cmd('train', '--client-id', a.client_id, '--skip-data-load')
    path = check(a.data_file)
    if path is None:
        return 1
    if a.command == 'check':
        return 0
    rc = app_cmd('init-db', '--client-id', a.client_id, '--data-file', str(path))
    if rc or a.command == 'load':
        return rc
    if has_kg_columns(path):
        rc = kg(a.client_id, a.top_states)
        if rc:
            return rc
    return app_cmd('train', '--client-id', a.client_id, '--skip-data-load')


if __name__ == '__main__':
    sys.exit(main())
