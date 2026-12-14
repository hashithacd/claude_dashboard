"""Single entry point for a fresh clone.

    python run.py check     verify Python packages and the input file
    python run.py load      load data/input/claims_input.csv into the database
    python run.py train     train the models on the loaded data
    python run.py app       start the Streamlit app
    python run.py all       check, load and train

Put the claims in data/input/claims_input.csv (one row per claim, header
already in place). Use --client-id to keep several data sets apart.
"""
import argparse
import importlib
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
INPUT = HERE / 'data' / 'input' / 'claims_input.csv'
REQUIRED = ['claim_id', 'subscriber_id', 'payer_id', 'carrier_name', 'provider_id',
            'procedure_code', 'diagnosis_code', 'claim_amount', 'service_date',
            'submission_date', 'denial_status']
PACKAGES = ['numpy', 'pandas', 'sklearn', 'tensorflow', 'sqlalchemy', 'streamlit',
            'networkx', 'scipy', 'pyarrow', 'openpyxl']


def prepare_dirs():
    for d in ['data/raw', 'data/processed', 'data/models', 'data/results', 'logs']:
        (HERE / d).mkdir(parents=True, exist_ok=True)


def check(strict=True):
    prepare_dirs()
    missing = []
    for p in PACKAGES:
        try:
            importlib.import_module(p)
        except ImportError:
            missing.append(p)
    if missing:
        print('Missing packages:', ', '.join(missing), '\nRun: pip install -r requirements.txt')
        return False
    if not INPUT.exists():
        print('Input file not found:', INPUT)
        return False
    import pandas as pd
    df = pd.read_csv(INPUT, nrows=5)
    absent = [c for c in REQUIRED if c not in df.columns]
    if absent:
        print('Input file lacks required columns:', ', '.join(absent))
        return False
    n = sum(1 for _ in open(INPUT, encoding='utf-8')) - 1
    if n < 1:
        print('Input file has a header only. Add your claims to', INPUT)
        return not strict
    print(f'OK: {n} claim rows in {INPUT.name}')
    return True


def app_cmd(*args):
    return subprocess.call([sys.executable, str(HERE / 'app.py'), *args], cwd=HERE)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=['check', 'load', 'train', 'app', 'all'])
    ap.add_argument('--client-id', default='default')
    a = ap.parse_args()
    if a.command == 'app':
        prepare_dirs()
        return subprocess.call([sys.executable, '-m', 'streamlit', 'run', 'streamlit_app.py'], cwd=HERE)
    if a.command == 'check':
        return 0 if check() else 1
    if not check():
        return 1
    if a.command in ('load', 'all'):
        rc = app_cmd('init-db', '--client-id', a.client_id, '--data-file', str(INPUT))
        if rc:
            return rc
    if a.command in ('train', 'all'):
        return app_cmd('train', '--client-id', a.client_id, '--skip-data-load')
    return 0


if __name__ == '__main__':
    sys.exit(main())
