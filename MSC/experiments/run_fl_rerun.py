"""Re-run of the neural-trunk federation with per-round validation logging.

Every arm starts from the same state: one locally trained embedding network per
client (the isolated start). The runner is resumable; finished arms are read back
from experiments/results_fl_rerun.json and skipped.

Stages
  prepare   snapshot the old client models, train the isolated embeddings
  main      FedProx, mu=0.01, no noise, 5 rounds (the run that stopped in round 5 before)
  post      retrain the classifiers on the isolated and on the federated trunk, evaluate on test
  sweep     mu in {0, 0.1} without noise, and noise levels at mu=0.01
  control   the same local epochs per round with no global trunk (isolated training continued)

Usage (from src/):  python ../experiments/run_fl_rerun.py [--stages prepare,main,post,sweep,control]

An arm that stopped part-way (finished: false) is run again from the isolated start.
"""
import argparse
import json
import logging
import os
import random
import shutil
import sys
import time
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / 'src'
sys.path.insert(0, str(SRC))
os.chdir(SRC)

import numpy as np  # noqa: E402

CLIENTS = ['hospital_a', 'hospital_b', 'hospital_c']
ROUNDS = 5
LOCAL_EPOCHS = 2
SEED = 42
OUT = Path(__file__).resolve().parent / 'results_fl_rerun.json'
SNAP = SRC / 'data' / 'fl_snapshots'
EPS_GRID = [1000.0, 100.0, 10.0, 1.0]
MU_GRID = [0.0, 0.1]

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
log = logging.getLogger('fl_rerun')


def seed_all():
    import tensorflow as tf
    random.seed(SEED)
    np.random.seed(SEED)
    tf.random.set_seed(SEED)


def load_results():
    return json.loads(OUT.read_text()) if OUT.exists() else {}


def save_results(res):
    OUT.write_text(json.dumps(res, indent=1, default=float))


def paths(cid):
    from config.config import get_client_paths
    return get_client_paths(cid)


def copy_client_files(cid, dest, patterns=('embedding_network*', 'vocabularies.pkl')):
    p = paths(cid)
    dest.mkdir(parents=True, exist_ok=True)
    for d in (p['models_dir'], p['processed_dir']):
        for pat in patterns:
            for f in d.glob(pat):
                shutil.copy2(f, dest / f.name)


def restore_client_files(cid, src):
    p = paths(cid)
    for f in src.iterdir():
        target = p['processed_dir'] if f.name == 'vocabularies.pkl' else p['models_dir']
        shutil.copy2(f, target / f.name)


def restore_all(tag):
    for cid in CLIENTS:
        restore_client_files(cid, SNAP / tag / cid)


def snapshot_all(tag):
    for cid in CLIENTS:
        copy_client_files(cid, SNAP / tag / cid)


def stage_prepare(res):
    if (SNAP / 'isolated').exists() and 'isolated' in res:
        log.info('prepare: already done')
        return
    # full copy of the models and processed objects from the earlier run, kept local
    prev = SNAP / 'previous_run'
    if not prev.exists():
        for cid in CLIENTS:
            p = paths(cid)
            shutil.copytree(p['models_dir'], prev / cid / 'models')
            shutil.copytree(p['processed_dir'], prev / cid / 'processed')
        g = Path(SRC / 'data' / 'models' / 'global')
        shutil.copytree(g, prev / 'global')
    from config.config import PREPROCESSING_CONFIG, EMBEDDING_CONFIG
    from embedding.embedding_network import EmbeddingPipeline
    from preprocessing.data_preprocessing import DataPreprocessor
    from federation.client import _validation_metrics
    iso = {}
    for cid in CLIENTS:
        seed_all()
        t0 = time.time()
        pre = DataPreprocessor(client_id=cid)
        df = pre.load_data_from_database()
        df_proc = pre.preprocess_pipeline(df, fit=True)
        X_train, X_val, X_test, y_train, y_val, y_test = pre.prepare_training_data(df_proc)
        ep = EmbeddingPipeline(PREPROCESSING_CONFIG['categorical_features'],
                               embedding_dim=EMBEDDING_CONFIG['embedding_dim'], client_id=cid)
        ep.fit(df_proc.loc[X_train.index], y_train)
        enc_val = ep.feature_selector.encode_features(df_proc.loc[X_val.index])
        m = _validation_metrics(ep.embedding_network, enc_val, y_val)
        m.update(n_train=len(X_train), n_val=len(X_val), seconds=time.time() - t0)
        iso[cid] = m
        log.info(f'isolated {cid}: {m}')
        import tensorflow as tf
        tf.keras.backend.clear_session()
    snapshot_all('isolated')
    res['isolated'] = iso
    save_results(res)


def run_arm(name, mu, eps, res):
    """One federated run from the isolated start; returns after saving per-round logs."""
    if res.get(name, {}).get('finished'):
        log.info(f'{name}: already done')
        return
    from federation.server import FederationServer
    from federation.privacy import compute_privacy_cost
    restore_all('isolated')
    seed_all()
    server = FederationServer(client_ids=CLIENTS, n_rounds=ROUNDS, local_epochs=LOCAL_EPOCHS, mu=mu,
                              dp_enabled=eps is not None, dp_epsilon=eps or 1.0,
                              dp_delta=1e-5, dp_max_norm=1.0)
    ck = server.global_model_dir / 'global_trunk.pkl'
    if ck.exists():
        ck.unlink()
    t0 = time.time()
    server.initialise_global_trunk()
    for r in range(1, ROUNDS + 1):
        server.run_round(r)
        res[name] = {'mu': mu, 'epsilon_per_round': eps, 'rounds_done': r,
                     'history': server.round_history, 'finished': False}
        save_results(res)
    server._distribute_global_trunk()
    entry = res[name]
    entry['finished'] = True
    entry['seconds'] = time.time() - t0
    if eps is not None:
        entry['privacy_cost'] = compute_privacy_cost(len(CLIENTS), ROUNDS, eps, 1e-5)
    save_results(res)


def stage_main(res):
    run_arm('fedprox_mu0.01', 0.01, None, res)
    if not (SNAP / 'federated').exists():
        snapshot_all('federated')
        shutil.copy2(SRC / 'data' / 'models' / 'global' / 'global_trunk.pkl', SNAP / 'federated_global_trunk.pkl')


def stage_post(res):
    from train import train_complete_pipeline
    from federation.experiments import evaluate_client_test_set
    res.setdefault('test', {})
    for state in ('isolated', 'federated'):
        if state in res['test']:
            continue
        restore_all(state)
        out = {}
        for cid in CLIENTS:
            seed_all()
            train_complete_pipeline(data_file=None, skip_data_load=True, skip_embedding=True, client_id=cid)
            m = evaluate_client_test_set(cid)
            out[cid] = {k: v for k, v in (m or {}).items() if isinstance(v, (int, float, str))}
            log.info(f'test {state} {cid}: {out[cid]}')
        res['test'][state] = out
        save_results(res)


def stage_sweep(res):
    for mu in MU_GRID:
        run_arm(f'fedprox_mu{mu}', mu, None, res)
    for eps in EPS_GRID:
        run_arm(f'fedprox_mu0.01_eps{eps}', 0.01, eps, res)


def stage_control(res):
    """Control arm: each client keeps training alone for the same epochs per round, without any global trunk."""
    if res.get('local_only', {}).get('finished'):
        return
    from federation.client import local_training_round
    restore_all('isolated')
    seed_all()
    history = []
    for r in range(1, ROUNDS + 1):
        cm = {}
        for cid in CLIENTS:
            out = local_training_round(client_id=cid, global_trunk_weights=None, n_local_epochs=LOCAL_EPOCHS, mu=0.0,
                                       dp_enabled=False)
            cm[cid] = {'n_samples': out['n_samples'], 'delta_norm': out['delta_norm'],
                       'val_before': out['val_before'], 'val_after': out['val_after']}
        history.append({'round': r, 'global_trunk_norm': None, 'mu': 0.0, 'client_metrics': cm})
        res['local_only'] = {'mu': 0.0, 'epsilon_per_round': None, 'rounds_done': r, 'history': history, 'finished': r == ROUNDS}
        save_results(res)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--stages', default='prepare,main,post,sweep')
    a = ap.parse_args()
    results = load_results()
    for st in a.stages.split(','):
        log.info(f'=== stage {st} ===')
        globals()[f'stage_{st}'](results)
    # leave the clients in the federated state, consistent with the retrained classifiers
    if (SNAP / 'federated').exists():
        restore_all('federated')
        shutil.copy2(SNAP / 'federated_global_trunk.pkl', SRC / 'data' / 'models' / 'global' / 'global_trunk.pkl')
    log.info('done')
