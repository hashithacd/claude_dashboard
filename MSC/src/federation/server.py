"""
Federated Learning server — coordinates training rounds and aggregates client updates.

FederationServer implements the FedProx protocol:
  1. Initialise global trunk from a pre-trained client model (or resume checkpoint)
  2. For each round:
       a. Select a random fraction of participating clients
       b. Each client runs local_training_round() → weight delta + data size
       c. FedAvg aggregation: W_new = W_global + Σ_k (n_k / N) × ΔW_k
       d. Checkpoint updated global trunk
  3. Distribute final global trunk to every client for local fine-tuning

Only the dense trunk (Dense 256→128→64) is federated.
Embedding lookup tables, scalers, carrier clusters, and XGBoost/LightGBM
classifiers remain fully client-local throughout.
"""
import pickle
import random
import logging
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from config.config import FEDERATION_CONFIG, PREPROCESSING_CONFIG, get_client_paths
from federation.utils import (
    get_trunk_weights, set_trunk_weights,
    apply_delta, zero_delta_like,
    save_global_weights, load_global_weights,
    trunk_l2_norm,
)
from federation.client import local_training_round

logger = logging.getLogger(__name__)


class FederationServer:
    """
    Coordinates federated training across multiple healthcare clients (hospitals).

    Usage::

        server = FederationServer(
            client_ids=['hospital_a', 'hospital_b', 'hospital_c'],
            n_rounds=10,
            local_epochs=5,
            mu=0.01,           # FedProx proximal weight
            dp_enabled=True,
            dp_epsilon=1.0,
        )
        server.train()         # runs all rounds + distributes final trunk
        print(server.summary())
    """

    def __init__(
        self,
        client_ids: List[str],
        n_rounds: int = None,
        client_fraction: float = None,
        local_epochs: int = None,
        mu: float = None,
        dp_enabled: bool = None,
        dp_epsilon: float = None,
        dp_delta: float = None,
        dp_max_norm: float = None,
    ):
        cfg = FEDERATION_CONFIG

        self.client_ids      = list(client_ids)
        self.n_rounds        = n_rounds        if n_rounds        is not None else cfg['n_rounds']
        self.client_fraction = client_fraction if client_fraction is not None else cfg['client_fraction']
        self.local_epochs    = local_epochs    if local_epochs    is not None else cfg['local_epochs']
        self.mu              = mu              if mu              is not None else cfg['fedprox_mu']
        self.dp_enabled      = dp_enabled      if dp_enabled      is not None else cfg['dp_enabled']
        self.dp_epsilon      = dp_epsilon      if dp_epsilon      is not None else cfg['dp_epsilon']
        self.dp_delta        = dp_delta        if dp_delta        is not None else cfg['dp_delta']
        self.dp_max_norm     = dp_max_norm     if dp_max_norm     is not None else cfg['dp_max_grad_norm']

        self.global_trunk_weights: Optional[List] = None
        self.global_model_dir = Path(cfg['global_model_dir'])
        self.global_model_dir.mkdir(parents=True, exist_ok=True)

        self.round_history: List[Dict] = []

    # ------------------------------------------------------------------
    # Initialisation
    # ------------------------------------------------------------------

    def initialise_global_trunk(self) -> None:
        """
        Bootstrap the global trunk weights.

        Priority:
          1. Load from saved checkpoint (allows resuming interrupted runs)
          2. Extract trunk from the first available pre-trained client model
          3. Raise RuntimeError if no trained models are available

        The bootstrapped trunk is saved as a checkpoint immediately.
        """
        checkpoint = self.global_model_dir / 'global_trunk.pkl'

        if checkpoint.exists():
            self.global_trunk_weights = load_global_weights(checkpoint)
            logger.info("Resumed global trunk from checkpoint")
            return

        logger.info("No checkpoint found — bootstrapping global trunk from a client model")

        for client_id in self.client_ids:
            try:
                from embedding.embedding_network import EmbeddingPipeline

                ep = EmbeddingPipeline(
                    categorical_features=PREPROCESSING_CONFIG['categorical_features'],
                    client_id=client_id,
                )
                ep.load()
                self.global_trunk_weights = get_trunk_weights(ep.embedding_network)

                logger.info(
                    f"Global trunk bootstrapped from client '{client_id}' — "
                    f"{len(self.global_trunk_weights)} trunk Dense layers, "
                    f"L2 norm={trunk_l2_norm(self.global_trunk_weights):.4f}"
                )
                save_global_weights(self.global_trunk_weights, checkpoint)
                return

            except FileNotFoundError:
                logger.debug(
                    f"Client '{client_id}' has no trained model — trying next"
                )
                continue

        raise RuntimeError(
            "No pre-trained client models found.\n"
            "Run 'python app.py train --client-id <id>' for at least one client "
            "before starting federated training."
        )

    # ------------------------------------------------------------------
    # Aggregation
    # ------------------------------------------------------------------

    def aggregate(self, client_results: List[Optional[Dict]]) -> List:
        """
        FedAvg aggregation: weighted average of weight deltas by local data size.

            W_new = W_global + Σ_k (n_k / N_total) × ΔW_k

        Only successful (non-None) client results are included.

        Args:
            client_results: List of dicts from local_training_round(), or None entries
                            for failed clients.

        Returns:
            Updated global trunk weights.
        """
        valid = [r for r in client_results if r is not None]

        if not valid:
            logger.warning("No valid client results — global trunk unchanged this round")
            return self.global_trunk_weights

        total_samples = sum(r['n_samples'] for r in valid)
        logger.info(
            f"Aggregating {len(valid)} client updates "
            f"(total samples: {total_samples})"
        )

        # Accumulate weighted deltas
        aggregated = zero_delta_like(valid[0]['weight_delta'])

        for result in valid:
            weight = result['n_samples'] / total_samples
            for layer_agg, layer_delta in zip(aggregated, result['weight_delta']):
                for i, (w_agg, w_delta) in enumerate(zip(layer_agg, layer_delta)):
                    layer_agg[i] = w_agg + weight * np.array(w_delta)

        # Apply aggregated delta to global trunk
        new_global = apply_delta(self.global_trunk_weights, aggregated)

        before_norm = trunk_l2_norm(self.global_trunk_weights)
        after_norm = trunk_l2_norm(new_global)
        logger.info(
            f"Global trunk updated: L2 norm {before_norm:.4f} → {after_norm:.4f}"
        )
        return new_global

    # ------------------------------------------------------------------
    # Round execution
    # ------------------------------------------------------------------

    def run_round(self, round_num: int) -> Dict:
        """
        Execute one complete federation round.

        Steps:
          1. Sample a fraction of clients
          2. Run local_training_round() on each selected client
          3. Aggregate results via FedAvg
          4. Save checkpoint

        Args:
            round_num: 1-indexed round number for logging.

        Returns:
            Dict with round metrics.
        """
        logger.info(f"\n{'='*60}")
        logger.info(f"  FEDERATION ROUND {round_num} / {self.n_rounds}")
        logger.info(f"{'='*60}")

        # Select participating clients
        n_selected = max(1, int(len(self.client_ids) * self.client_fraction))
        selected = random.sample(self.client_ids, n_selected)
        logger.info(f"Participating clients ({n_selected}): {selected}")

        # Run local training on each selected client
        client_results = []
        for client_id in selected:
            try:
                result = local_training_round(
                    client_id=client_id,
                    global_trunk_weights=self.global_trunk_weights,
                    n_local_epochs=self.local_epochs,
                    mu=self.mu,
                    dp_enabled=self.dp_enabled,
                    dp_epsilon=self.dp_epsilon,
                    dp_delta=self.dp_delta,
                    dp_max_norm=self.dp_max_norm,
                )
                client_results.append(result)

            except Exception as exc:
                logger.error(
                    f"[FL Client {client_id}] Round {round_num} failed: {exc}",
                    exc_info=True,
                )
                client_results.append(None)

        # Aggregate and update global trunk
        self.global_trunk_weights = self.aggregate(client_results)

        # Persist checkpoint after every round (allows safe resume)
        save_global_weights(
            self.global_trunk_weights,
            self.global_model_dir / 'global_trunk.pkl',
        )

        n_success = sum(1 for r in client_results if r is not None)
        round_metrics = {
            'round': round_num,
            'n_selected': n_selected,
            'n_successful': n_success,
            'clients': selected,
            'global_trunk_norm': trunk_l2_norm(self.global_trunk_weights),
            'mu': self.mu,
            'dp_enabled': self.dp_enabled,
            'dp_epsilon': self.dp_epsilon if self.dp_enabled else None,
            'client_metrics': {
                r['client_id']: {
                    'n_samples': r['n_samples'],
                    'delta_norm': r.get('delta_norm'),
                    'val_before': r.get('val_before'),
                    'val_after': r.get('val_after'),
                }
                for r in client_results if r is not None
            },
        }
        self.round_history.append(round_metrics)
        # Keep the history on disk after every round so an interrupted run still leaves a log
        with open(self.global_model_dir / 'federation_history.pkl', 'wb') as f:
            pickle.dump(self.round_history, f)

        logger.info(
            f"Round {round_num} done — "
            f"{n_success}/{n_selected} clients, "
            f"trunk norm={round_metrics['global_trunk_norm']:.4f}"
        )
        return round_metrics

    # ------------------------------------------------------------------
    # Full training loop
    # ------------------------------------------------------------------

    def train(self) -> None:
        """
        Run all FL rounds, then distribute the final global trunk.

        Full workflow:
          1. Initialise / resume global trunk checkpoint
          2. Run self.n_rounds of federated training
          3. Distribute final global trunk to every client
          4. Save federation history log

        After this call, each client's embedding model contains the
        globally-improved trunk weights. Local XGBoost/LightGBM classifiers
        should then be retrained with:
            python app.py train --client-id <id> --skip-data-load
        """
        logger.info("\n" + "="*60)
        logger.info("FEDERATED LEARNING — TRAINING START")
        logger.info(f"  Clients        : {self.client_ids}")
        logger.info(f"  Rounds         : {self.n_rounds}")
        logger.info(f"  Local epochs   : {self.local_epochs}")
        logger.info(f"  Client fraction: {self.client_fraction}")
        logger.info(f"  FedProx μ      : {self.mu}")
        logger.info(
            f"  Diff. Privacy  : {'ON' if self.dp_enabled else 'OFF'}"
            + (f"  (ε={self.dp_epsilon}, δ={self.dp_delta})" if self.dp_enabled else "")
        )
        logger.info("="*60)

        self.initialise_global_trunk()

        for r in range(1, self.n_rounds + 1):
            self.run_round(r)

        logger.info("\nDistributing final global trunk to all clients...")
        self._distribute_global_trunk()

        # Save history
        history_path = self.global_model_dir / 'federation_history.pkl'
        with open(history_path, 'wb') as f:
            pickle.dump(self.round_history, f)

        logger.info("\n" + "="*60)
        logger.info("FEDERATED TRAINING COMPLETE")
        logger.info(f"  Global trunk   : {self.global_model_dir / 'global_trunk.pkl'}")
        logger.info(f"  History log    : {history_path}")
        logger.info(
            f"  Next step      : retrain local classifiers per client with\n"
            f"    python app.py train --client-id <id> --skip-data-load"
        )
        logger.info("="*60)

    # ------------------------------------------------------------------
    # Global trunk distribution
    # ------------------------------------------------------------------

    def _distribute_global_trunk(self) -> None:
        """
        Inject the final global trunk into every client's saved embedding model.

        This makes the globally-improved representations available for the
        subsequent local classifier retraining step without any additional
        data loading.
        """
        for client_id in self.client_ids:
            try:
                from embedding.embedding_network import EmbeddingPipeline

                ep = EmbeddingPipeline(
                    categorical_features=PREPROCESSING_CONFIG['categorical_features'],
                    client_id=client_id,
                )
                ep.load()
                set_trunk_weights(ep.embedding_network, self.global_trunk_weights)

                client_model_dir = get_client_paths(client_id)['models_dir']
                ep.embedding_network.save_model(
                    client_model_dir / 'embedding_network.h5'
                )
                logger.info(
                    f"[Client {client_id}] Global trunk distributed and model saved"
                )

            except FileNotFoundError:
                logger.warning(
                    f"[Client {client_id}] No local model found — skipping distribution"
                )
            except Exception as exc:
                logger.error(
                    f"[Client {client_id}] Distribution failed: {exc}", exc_info=True
                )

    # ------------------------------------------------------------------
    # Utilities
    # ------------------------------------------------------------------

    def summary(self) -> str:
        """Return a human-readable training summary."""
        lines = [
            "Federation Summary",
            f"  Clients          : {len(self.client_ids)}  {self.client_ids}",
            f"  Rounds completed : {len(self.round_history)} / {self.n_rounds}",
            f"  FedProx μ        : {self.mu}",
            f"  Differential DP  : {'ON' if self.dp_enabled else 'OFF'}"
            + (f" (ε={self.dp_epsilon}, δ={self.dp_delta})" if self.dp_enabled else ""),
            "",
            "  Round Log:",
        ]
        for r in self.round_history:
            lines.append(
                f"    Round {r['round']:>3} — "
                f"{r['n_successful']}/{r['n_selected']} clients succeeded, "
                f"trunk norm={r['global_trunk_norm']:.4f}"
            )
        return "\n".join(lines)
