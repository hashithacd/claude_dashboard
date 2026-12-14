"""
Federated Learning Experiment Framework.

Provides FLExperiment — a comparison harness that runs:
  1. Baseline: each client trains in complete isolation
  2. Federated training (FedAvg or FedProx) with per-round tracking
  3. Ablation sweeps over μ and ε
  4. Privacy-utility tradeoff analysis

All results are stored as dicts/DataFrames and can be plotted or saved to disk.
"""
import logging
import pickle
import numpy as np
from pathlib import Path
from typing import List, Dict, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Client evaluation helper
# ---------------------------------------------------------------------------

def evaluate_client_test_set(client_id: str) -> Dict:
    """
    Load a client's trained pipeline and evaluate on its local test set.

    Returns a dict with accuracy, f1_weighted, and per-class recall.
    Returns None if the client has no trained model.
    """
    try:
        from preprocessing.data_preprocessing import DataPreprocessor
        from embedding.embedding_network import EmbeddingPipeline
        from models.clustering.carrier_clustering import CarrierClusterer
        from models.classification.ensemble_model import ClusterEnsembleManager, EnsembleModel
        from utils.metrics import calculate_classification_metrics
        from config.config import PREPROCESSING_CONFIG, get_client_paths

        # Load data + preprocessor
        preprocessor = DataPreprocessor(client_id=client_id)
        df = preprocessor.load_data_from_database()
        if len(df) == 0:
            logger.warning(f"[Eval {client_id}] No data in database")
            return None

        preprocessor.load_preprocessor()          # fitted scaler and encoders of the client
        df_proc = preprocessor.preprocess_pipeline(df, fit=False)
        X_train, X_val, X_test, y_train, y_val, y_test = \
            preprocessor.prepare_training_data(df_proc)

        # Load embedding pipeline
        ep = EmbeddingPipeline(
            categorical_features=PREPROCESSING_CONFIG['categorical_features'],
            client_id=client_id
        )
        ep.load()

        test_emb = ep.transform(df_proc.loc[X_test.index])
        numerical_cols = [c for c in X_test.columns if not c.endswith('_encoded')]
        X_test_aug = np.hstack([test_emb, X_test[numerical_cols].values])

        # Load clustering model + assign test clusters
        clusterer = CarrierClusterer(client_id=client_id)
        clusterer.load_model()

        carrier_feat = df_proc.loc[X_test.index].groupby(
            ['carrier_name', 'payer_id']
        ).agg({'claim_amount': ['count', 'mean']}).reset_index()
        carrier_feat.columns = ['carrier_name', 'payer_id', 'total_claims', 'avg_claim_amount']
        carrier_feat['denial_rate'] = 0.1  # default at inference time
        cluster_labels_carrier = clusterer.predict(carrier_feat)
        carrier_map = dict(zip(
            carrier_feat.apply(lambda r: (r['carrier_name'], r['payer_id']), axis=1),
            cluster_labels_carrier
        ))
        test_clusters = df_proc.loc[X_test.index].apply(
            lambda r: carrier_map.get((r['carrier_name'], r['payer_id']), 0), axis=1
        ).values

        # Load ensembles
        client_model_dir = get_client_paths(client_id)['models_dir']
        ensemble_manager = ClusterEnsembleManager(client_id=client_id)
        for cid in range(clusterer.n_clusters):
            path = client_model_dir / f'ensemble_cluster_{cid}.pkl'
            if path.exists():
                ens = EnsembleModel({})
                ens.load_model(path)
                ensemble_manager.cluster_ensembles[cid] = ens

        if not ensemble_manager.cluster_ensembles:
            logger.warning(f"[Eval {client_id}] No ensemble models found")
            return None

        predictions = ensemble_manager.predict(X_test_aug, test_clusters)
        metrics = calculate_classification_metrics(y_test, predictions)
        metrics['client_id'] = client_id
        metrics['n_test'] = len(y_test)
        return metrics

    except Exception as exc:
        logger.error(f"[Eval {client_id}] Evaluation failed: {exc}", exc_info=True)
        return None

    finally:
        # Release the client's dataframes, embedding model and ensembles before the next client loads
        import gc
        try:
            import tensorflow as tf
            tf.keras.backend.clear_session()
        except Exception:
            pass
        gc.collect()


# ---------------------------------------------------------------------------
# Main experiment class
# ---------------------------------------------------------------------------

class FLExperiment:
    """
    Compare isolated baseline training vs federated learning across clients.

    Usage::

        exp = FLExperiment(client_ids=['hospital_a', 'hospital_b'], n_rounds=10)
        baseline = exp.run_baseline()
        fl_results = exp.run_fl_rounds(mu=0.01)
        exp.compare(baseline, fl_results)
        exp.privacy_utility_report()
    """

    def __init__(self,
                 client_ids: List[str],
                 n_rounds: int = 10,
                 local_epochs: int = 5,
                 output_dir: str = None):
        self.client_ids = client_ids
        self.n_rounds = n_rounds
        self.local_epochs = local_epochs
        self.output_dir = Path(output_dir) if output_dir else Path('experiments')
        self.output_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Baseline
    # ------------------------------------------------------------------

    def run_baseline(self) -> Dict[str, Dict]:
        """
        Evaluate each client's independently-trained model on its local test set.

        Returns:
            Dict mapping client_id → metrics dict.
        """
        logger.info("=" * 60)
        logger.info("BASELINE: isolated per-client evaluation")
        logger.info("=" * 60)

        import time
        from utils import results_store as rs
        t0 = time.time()
        run_id = self._safe(rs.new_run, 'baseline', ','.join(self.client_ids))
        results = {}
        for client_id in self.client_ids:
            logger.info(f"Evaluating baseline for '{client_id}'...")
            metrics = evaluate_client_test_set(client_id)
            if metrics:
                results[client_id] = metrics
                self._safe(rs.log_metrics, run_id, metrics, scope='test', client_id=client_id)
                logger.info(
                    f"  {client_id}: accuracy={metrics.get('accuracy', 0):.4f}, "
                    f"f1={metrics.get('f1_weighted', 0):.4f}"
                )

        self._save('baseline_results.pkl', results)
        if run_id:
            self._safe(rs.finish_run, run_id, t0)
        return results

    # ------------------------------------------------------------------
    # Federated training with per-round tracking
    # ------------------------------------------------------------------

    def run_fl_rounds(self,
                      mu: float = 0.01,
                      dp_epsilon: float = None,
                      dp_delta: float = 1e-5,
                      dp_max_norm: float = 1.0) -> List[Dict]:
        """
        Run federated training and evaluate all clients after each round.

        Args:
            mu:         FedProx proximal weight (0 = FedAvg).
            dp_epsilon: Privacy budget ε (None = no DP).

        Returns:
            List of per-round dicts: {round, client_metrics, global_accuracy}.
        """
        from federation.server import FederationServer

        dp_on = dp_epsilon is not None
        label = f"mu={mu}" + (f"_eps={dp_epsilon}" if dp_on else "")
        logger.info("=" * 60)
        logger.info(f"FL TRAINING: {label}")
        logger.info("=" * 60)

        server = FederationServer(
            client_ids=self.client_ids,
            n_rounds=self.n_rounds,
            local_epochs=self.local_epochs,
            mu=mu,
            dp_enabled=dp_on,
            dp_epsilon=dp_epsilon or 1.0,
            dp_delta=dp_delta,
            dp_max_norm=dp_max_norm,
        )
        server.initialise_global_trunk()

        import time
        from utils import results_store as rs
        t0 = time.time()
        run_id = self._safe(rs.new_run, 'fl', ','.join(self.client_ids),
                            config={'mu': mu, 'dp_epsilon': dp_epsilon, 'dp_delta': dp_delta,
                                    'n_rounds': self.n_rounds, 'local_epochs': self.local_epochs})
        round_history = []

        for r in range(1, self.n_rounds + 1):
            server.run_round(r)

            # Distribute trunk and evaluate all clients
            server._distribute_global_trunk()

            round_metrics = {'round': r, 'mu': mu, 'dp_epsilon': dp_epsilon}
            client_metrics = {}

            for client_id in self.client_ids:
                m = evaluate_client_test_set(client_id)
                if m:
                    client_metrics[client_id] = m

            for cid, m in client_metrics.items():
                self._safe(rs.log_metrics, run_id, m, scope='test', client_id=cid, round=r)
            if client_metrics:
                round_metrics['client_metrics'] = client_metrics
                round_metrics['global_accuracy'] = np.mean(
                    [m['accuracy'] for m in client_metrics.values()]
                )
                round_metrics['global_f1'] = np.mean(
                    [m.get('f1_weighted', 0) for m in client_metrics.values()]
                )
                logger.info(
                    f"Round {r}: global_acc={round_metrics['global_accuracy']:.4f}, "
                    f"global_f1={round_metrics['global_f1']:.4f}"
                )

            round_history.append(round_metrics)

        self._save(f'fl_rounds_{label}.pkl', round_history)
        if run_id:
            self._safe(rs.finish_run, run_id, t0)
        return round_history

    # ------------------------------------------------------------------
    # Ablation sweeps
    # ------------------------------------------------------------------

    def run_ablation(self,
                     mu_values: List[float] = None,
                     epsilon_values: List[float] = None) -> Dict:
        """
        Sweep μ and ε values to study their effect on accuracy.

        Args:
            mu_values:      List of proximal weights to try.
            epsilon_values: List of DP budgets to try (None = no DP).

        Returns:
            Dict mapping config_label → final round metrics.
        """
        mu_values = mu_values or [0.0, 0.01, 0.1]
        epsilon_values = epsilon_values or [None, 1.0, 0.5, 0.1]

        ablation_results = {}

        for mu in mu_values:
            for eps in epsilon_values:
                label = f"mu={mu}" + (f"_eps={eps}" if eps else "_nodp")
                logger.info(f"\nAblation: {label}")
                try:
                    history = self.run_fl_rounds(mu=mu, dp_epsilon=eps)
                    final = history[-1] if history else {}
                    ablation_results[label] = {
                        'mu': mu,
                        'dp_epsilon': eps,
                        'final_global_accuracy': final.get('global_accuracy'),
                        'final_global_f1': final.get('global_f1'),
                        'n_rounds': len(history),
                    }
                except Exception as exc:
                    logger.error(f"Ablation '{label}' failed: {exc}")

        self._save('ablation_results.pkl', ablation_results)
        try:
            import pandas as pd
            from utils import results_store as rs
            rs.save_frame('ablation', pd.DataFrame(ablation_results.values()))
        except Exception as exc:
            logger.warning(f"Ablation store failed: {exc}")
        return ablation_results

    # ------------------------------------------------------------------
    # Comparison and reporting
    # ------------------------------------------------------------------

    def compare(self, baseline: Dict, fl_results: List[Dict]) -> None:
        """Print accuracy delta: FL final round vs baseline, per client."""
        if not fl_results:
            logger.warning("No FL results to compare")
            return

        final_round = fl_results[-1]
        logger.info("\n" + "=" * 60)
        logger.info("FL vs BASELINE COMPARISON (final round)")
        logger.info("=" * 60)
        logger.info(f"{'Client':<20} {'Baseline Acc':>14} {'FL Acc':>10} {'Delta':>8}")
        logger.info("-" * 56)

        for client_id in self.client_ids:
            base_acc = baseline.get(client_id, {}).get('accuracy', float('nan'))
            fl_acc = final_round.get('client_metrics', {}).get(
                client_id, {}
            ).get('accuracy', float('nan'))
            delta = fl_acc - base_acc if not (np.isnan(base_acc) or np.isnan(fl_acc)) else float('nan')
            sign = '+' if delta > 0 else ''
            logger.info(
                f"{client_id:<20} {base_acc:>14.4f} {fl_acc:>10.4f} {sign}{delta:>7.4f}"
            )

        logger.info("=" * 60)

    def privacy_utility_report(self, ablation_results: Dict = None) -> None:
        """Print privacy budget ε vs accuracy table."""
        if ablation_results is None:
            path = self.output_dir / 'ablation_results.pkl'
            if path.exists():
                with open(path, 'rb') as f:
                    ablation_results = pickle.load(f)
            else:
                logger.warning("No ablation results found. Run run_ablation() first.")
                return

        logger.info("\n" + "=" * 60)
        logger.info("PRIVACY-UTILITY TRADEOFF")
        logger.info("=" * 60)
        logger.info(f"{'Config':<25} {'ε':>8} {'Accuracy':>12} {'F1':>10}")
        logger.info("-" * 58)

        for label, r in sorted(ablation_results.items()):
            eps_str = str(r['dp_epsilon']) if r['dp_epsilon'] else '∞ (no DP)'
            acc = r['final_global_accuracy']
            f1 = r['final_global_f1']
            acc_str = f"{acc:.4f}" if acc is not None else "N/A"
            f1_str = f"{f1:.4f}" if f1 is not None else "N/A"
            logger.info(f"{label:<25} {eps_str:>8} {acc_str:>12} {f1_str:>10}")

        logger.info("=" * 60)

    def plot_convergence(self, fl_results: List[Dict], save_path: str = None) -> None:
        """Plot global accuracy and F1 vs federation round."""
        try:
            import matplotlib.pyplot as plt

            rounds = [r['round'] for r in fl_results if 'global_accuracy' in r]
            accuracies = [r['global_accuracy'] for r in fl_results if 'global_accuracy' in r]
            f1s = [r.get('global_f1', 0) for r in fl_results if 'global_accuracy' in r]

            fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))

            ax1.plot(rounds, accuracies, 'b-o', linewidth=2, markersize=6)
            ax1.set_xlabel('Federation Round')
            ax1.set_ylabel('Global Accuracy')
            ax1.set_title('FL Convergence — Accuracy')
            ax1.grid(True, alpha=0.3)

            ax2.plot(rounds, f1s, 'g-s', linewidth=2, markersize=6)
            ax2.set_xlabel('Federation Round')
            ax2.set_ylabel('Global F1 (weighted)')
            ax2.set_title('FL Convergence — F1 Score')
            ax2.grid(True, alpha=0.3)

            plt.tight_layout()
            out = save_path or str(self.output_dir / 'convergence.png')
            plt.savefig(out, dpi=150, bbox_inches='tight')
            logger.info(f"Convergence plot saved to {out}")
            plt.close()

        except ImportError:
            logger.warning("matplotlib not available — skipping convergence plot")

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    @staticmethod
    def _safe(fn, *a, **k):
        try:
            return fn(*a, **k)
        except Exception as exc:  # reporting must never break an experiment
            logger.warning(f"results_store call failed: {exc}")

    def _save(self, filename: str, data) -> None:
        path = self.output_dir / filename
        with open(path, 'wb') as f:
            pickle.dump(data, f)
        logger.debug(f"Saved experiment results to {path}")
