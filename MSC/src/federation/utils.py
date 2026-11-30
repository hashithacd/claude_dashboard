"""
Federated Learning utility functions.

Handles weight extraction/injection for the shared dense trunk,
delta computation, and persistence helpers.
"""
import pickle
import logging
import numpy as np
from pathlib import Path
from typing import List

logger = logging.getLogger(__name__)

# Type alias: a trunk is a list-of-layers, each layer is a list of weight arrays
TrunkWeights = List[List[np.ndarray]]


def get_trunk_weights(embedding_network) -> TrunkWeights:
    """
    Extract the shared dense trunk weights from a trained EmbeddingNetwork.

    The trunk is every Dense layer except the final output head, whose
    output dimension equals n_classes and therefore differs per client.

    Returns:
        List of [kernel, bias] pairs for each trunk Dense layer.
    """
    from tensorflow.keras import layers as keras_layers

    dense_layers = [
        layer for layer in embedding_network.model.layers
        if isinstance(layer, keras_layers.Dense)
    ]
    trunk = dense_layers[:-1]   # exclude output head
    weights = [layer.get_weights() for layer in trunk]
    logger.debug(f"Extracted trunk: {len(trunk)} Dense layers")
    return weights


def set_trunk_weights(embedding_network, trunk_weights: TrunkWeights) -> None:
    """
    Inject global dense trunk weights into a client's EmbeddingNetwork.

    Only sets the shared layers; the client's output head (n_classes-dependent)
    and embedding lookup tables (vocab-size-dependent) are left untouched.
    """
    from tensorflow.keras import layers as keras_layers

    dense_layers = [
        layer for layer in embedding_network.model.layers
        if isinstance(layer, keras_layers.Dense)
    ]
    trunk = dense_layers[:-1]

    if len(trunk) != len(trunk_weights):
        raise ValueError(
            f"Trunk mismatch: model has {len(trunk)} dense layers, "
            f"but received {len(trunk_weights)} weight groups."
        )

    for layer, weights in zip(trunk, trunk_weights):
        layer.set_weights(weights)

    logger.debug(f"Injected global trunk into {len(trunk)} Dense layers")


def compute_delta(
    updated: TrunkWeights,
    global_weights: TrunkWeights,
) -> TrunkWeights:
    """
    Compute per-layer weight delta: updated − global.

    Args:
        updated:        Trunk weights after local training.
        global_weights: Trunk weights that were injected before training.

    Returns:
        Delta with the same shape as updated.
    """
    return [
        [u - g for u, g in zip(layer_u, layer_g)]
        for layer_u, layer_g in zip(updated, global_weights)
    ]


def apply_delta(
    global_weights: TrunkWeights,
    delta: TrunkWeights,
    scale: float = 1.0,
) -> TrunkWeights:
    """
    Apply a (optionally scaled) delta to global trunk weights.

    W_new = W_global + scale * delta
    """
    return [
        [g + scale * d for g, d in zip(layer_g, layer_d)]
        for layer_g, layer_d in zip(global_weights, delta)
    ]


def zero_delta_like(trunk_weights: TrunkWeights) -> TrunkWeights:
    """Return a zero delta matching the shape of trunk_weights."""
    return [[np.zeros_like(w) for w in layer] for layer in trunk_weights]


def save_global_weights(weights: TrunkWeights, filepath: Path) -> None:
    """Persist global trunk weights to disk."""
    filepath = Path(filepath)
    filepath.parent.mkdir(parents=True, exist_ok=True)
    with open(filepath, 'wb') as f:
        pickle.dump(weights, f)
    logger.info(f"Global trunk weights saved → {filepath}")


def load_global_weights(filepath: Path) -> TrunkWeights:
    """Load global trunk weights from disk."""
    with open(filepath, 'rb') as f:
        weights = pickle.load(f)
    logger.info(f"Global trunk weights loaded ← {filepath}")
    return weights


def trunk_l2_norm(trunk_weights: TrunkWeights) -> float:
    """Compute the total L2 norm across all trunk weight arrays."""
    return float(np.sqrt(sum(np.sum(w ** 2) for layer in trunk_weights for w in layer)))
