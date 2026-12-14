"""
Federated Learning client — executes one local training round per FL iteration.

Each call to local_training_round():
  1. Loads the client's preprocessed data from its local database
  2. Loads the client's embedding pipeline (local vocabularies + current model)
  3. Injects the global trunk weights received from the server
  4. Runs E local epochs with FedProx loss to prevent drift
  5. Computes the weight delta: updated_trunk − global_trunk
  6. Optionally privatizes the delta with (ε,δ)-DP Gaussian noise
  7. Returns the delta and local data size for server-side FedAvg aggregation

The raw claim data never leaves this function — only the weight delta is returned.
"""
import logging
import numpy as np
from typing import Dict, List, Optional

from config.config import PREPROCESSING_CONFIG, FEDERATION_CONFIG, get_client_paths
from federation.utils import (
    get_trunk_weights, set_trunk_weights,
    compute_delta, trunk_l2_norm,
)
from federation.privacy import privatize_delta

logger = logging.getLogger(__name__)


def _validation_metrics(network, encoded_val, y_val) -> Dict:
    """Cross-entropy loss and accuracy of the client's embedding network on its validation split."""
    import tensorflow as tf
    probs = network.model(encoded_val, training=False).numpy()
    y = np.asarray(y_val).astype(int)
    loss = float(tf.keras.losses.SparseCategoricalCrossentropy()(y, probs))
    pred = probs.argmax(axis=1)
    from sklearn.metrics import f1_score
    return {
        'val_loss': loss,
        'val_accuracy': float((pred == y).mean()),
        'val_macro_f1': float(f1_score(y, pred, average='macro', zero_division=0)),
    }


# Preprocessed splits per client. The data does not change between rounds, and the
# categorical encoding of a client's frame is the slowest step, so it is done once per process.
_DATA_CACHE: Dict[str, tuple] = {}


def _local_training_round(
    client_id: str,
    global_trunk_weights: Optional[List],
    n_local_epochs: int = None,
    mu: float = None,
    dp_enabled: bool = None,
    dp_epsilon: float = None,
    dp_delta: float = None,
    dp_max_norm: float = None,
) -> Optional[Dict]:
    """
    Execute one FL round on a single client.

    Args:
        client_id:            Client identifier (matches a trained local model).
        global_trunk_weights: Dense trunk weights from the FL server.
                              Pass None on the very first round (cold start).
        n_local_epochs:       Local training epochs. Defaults to FEDERATION_CONFIG value.
        mu:                   FedProx proximal weight μ. 0 = standard FedAvg.
        dp_enabled:           Apply differential privacy to the weight delta.
        dp_epsilon:           Privacy budget ε.
        dp_delta:             DP failure probability δ.
        dp_max_norm:          L2 clipping bound for sensitivity control.

    Returns:
        Dict with keys:
            client_id     — echo of the client identifier
            weight_delta  — TrunkWeights delta (updated − global)
            n_samples     — local training set size (used for FedAvg weighting)
        Returns None if the client has no data or its model cannot be loaded.
    """
    # Resolve defaults from config
    cfg = FEDERATION_CONFIG
    n_local_epochs = n_local_epochs if n_local_epochs is not None else cfg['local_epochs']
    mu             = mu             if mu             is not None else cfg['fedprox_mu']
    dp_enabled     = dp_enabled     if dp_enabled     is not None else cfg['dp_enabled']
    dp_epsilon     = dp_epsilon     if dp_epsilon     is not None else cfg['dp_epsilon']
    dp_delta       = dp_delta       if dp_delta       is not None else cfg['dp_delta']
    dp_max_norm    = dp_max_norm    if dp_max_norm    is not None else cfg['dp_max_grad_norm']

    logger.info(
        f"[FL Client {client_id}] Starting local round — "
        f"{n_local_epochs} epochs, μ={mu}, DP={'on' if dp_enabled else 'off'}"
    )

    # ------------------------------------------------------------------
    # 1. Load client data
    # ------------------------------------------------------------------
    try:
        if client_id in _DATA_CACHE:
            df_processed, X_train, X_val, y_train, y_val = _DATA_CACHE[client_id]
        else:
            from preprocessing.data_preprocessing import DataPreprocessor

            preprocessor = DataPreprocessor(client_id=client_id)
            df_raw = preprocessor.load_data_from_database()

            if len(df_raw) == 0:
                logger.warning(f"[FL Client {client_id}] No data in database — skipping round")
                return None

            # Reuse the scaler/encoders fitted during local training
            try:
                preprocessor.load_preprocessor()
                fit_preproc = False
            except FileNotFoundError:
                fit_preproc = True
            df_processed = preprocessor.preprocess_pipeline(df_raw, fit=fit_preproc)
            X_train, X_val, _, y_train, y_val, _ = preprocessor.prepare_training_data(
                df_processed
            )
            _DATA_CACHE[client_id] = (df_processed, X_train, X_val, y_train, y_val)
        n_samples = len(X_train)
        logger.info(f"[FL Client {client_id}] Loaded {n_samples} training samples")

    except Exception as e:
        logger.error(f"[FL Client {client_id}] Data loading failed: {e}", exc_info=True)
        return None

    # ------------------------------------------------------------------
    # 2. Load client's local embedding pipeline
    # ------------------------------------------------------------------
    try:
        from embedding.embedding_network import EmbeddingPipeline

        ep = EmbeddingPipeline(
            categorical_features=PREPROCESSING_CONFIG['categorical_features'],
            client_id=client_id,
        )
        ep.load()
        logger.info(f"[FL Client {client_id}] Embedding pipeline loaded")

    except FileNotFoundError:
        logger.error(
            f"[FL Client {client_id}] No trained embedding model found. "
            f"Run 'python app.py train --client-id {client_id}' first."
        )
        return None

    # ------------------------------------------------------------------
    # 3. Inject global trunk weights
    # ------------------------------------------------------------------
    if global_trunk_weights is not None:
        set_trunk_weights(ep.embedding_network, global_trunk_weights)
        reference_weights = global_trunk_weights
        logger.info(f"[FL Client {client_id}] Global trunk injected")
    else:
        # First round — no global trunk yet; use client's own weights as reference
        reference_weights = get_trunk_weights(ep.embedding_network)
        logger.info(
            f"[FL Client {client_id}] First round — using local trunk as reference"
        )

    # ------------------------------------------------------------------
    # 4. Encode features for embedding network input
    #    (feature_selector.encode_features() maps raw categoricals via
    #     the client's vocabulary — not the preprocessor's label encoders)
    # ------------------------------------------------------------------
    encoded_train = ep.feature_selector.encode_features(
        df_processed.loc[X_train.index]
    )
    encoded_val = ep.feature_selector.encode_features(
        df_processed.loc[X_val.index]
    )

    # Validation of the model as received (global trunk injected, local embeddings and head)
    val_before = _validation_metrics(ep.embedding_network, encoded_val, y_val)
    logger.info(
        f"[FL Client {client_id}] Validation before local training: "
        f"loss={val_before['val_loss']:.4f} acc={val_before['val_accuracy']:.4f}"
    )

    # ------------------------------------------------------------------
    # 5. FedProx local training
    # ------------------------------------------------------------------
    logger.info(f"[FL Client {client_id}] Running FedProx training...")
    ep.embedding_network.train_fedprox(
        X_train=encoded_train,
        y_train=y_train,
        X_val=encoded_val,
        y_val=y_val,
        global_trunk_weights=global_trunk_weights,   # None on first round → no proximal term
        n_epochs=n_local_epochs,
        mu=mu,
    )

    val_after = _validation_metrics(ep.embedding_network, encoded_val, y_val)
    logger.info(
        f"[FL Client {client_id}] Validation after local training: "
        f"loss={val_after['val_loss']:.4f} acc={val_after['val_accuracy']:.4f}"
    )

    # Persist updated model back to client's local storage
    client_paths = get_client_paths(client_id)
    ep.embedding_network.save_model(
        client_paths['models_dir'] / 'embedding_network.h5'
    )
    logger.info(f"[FL Client {client_id}] Updated embedding model saved locally")

    # ------------------------------------------------------------------
    # 6. Compute weight delta
    # ------------------------------------------------------------------
    updated_weights = get_trunk_weights(ep.embedding_network)
    delta = compute_delta(updated_weights, reference_weights)

    delta_norm = trunk_l2_norm(delta)
    logger.info(f"[FL Client {client_id}] Weight delta L2 norm: {delta_norm:.6f}")

    # ------------------------------------------------------------------
    # 7. Apply differential privacy (optional)
    # ------------------------------------------------------------------
    if dp_enabled:
        delta = privatize_delta(
            delta,
            max_norm=dp_max_norm,
            epsilon=dp_epsilon,
            delta_dp=dp_delta,
        )
        logger.info(
            f"[FL Client {client_id}] DP noise applied "
            f"(ε={dp_epsilon}, δ={dp_delta}, S={dp_max_norm})"
        )

    logger.info(f"[FL Client {client_id}] Round complete — {n_samples} samples contributed")

    return {
        'client_id': client_id,
        'weight_delta': delta,
        'n_samples': n_samples,
        'val_before': val_before,
        'val_after': val_after,
        'delta_norm': float(delta_norm),
    }


def local_training_round(*args, **kwargs):
    """Run one client round, then release Keras/TF graphs and DataFrames.

    Clients run sequentially in one process; without this, every client's model,
    optimizer state and pandas frames stay alive until the process ends.
    """
    import gc
    try:
        return _local_training_round(*args, **kwargs)
    finally:
        try:
            import tensorflow as tf
            tf.keras.backend.clear_session()
        except Exception:
            pass
        gc.collect()
