"""
Federated Learning package for Healthcare Claims Denial Prediction.

Public API:

    FederationServer     — orchestrates FL rounds and FedAvg aggregation
    local_training_round — runs one local FedProx epoch on a single client

    Weight helpers (federation.utils):
        get_trunk_weights    — extract shared Dense trunk from EmbeddingNetwork
        set_trunk_weights    — inject global trunk into a client's model
        compute_delta        — updated_weights − global_weights
        apply_delta          — W_global + scale × delta
        save_global_weights  — persist trunk to disk
        load_global_weights  — restore trunk from disk

    Privacy helpers (federation.privacy):
        clip_weight_delta    — bound L2 norm for DP sensitivity
        add_gaussian_noise   — Gaussian mechanism for (ε,δ)-DP
        privatize_delta      — clip + noise in one call
        compute_privacy_cost — estimate total ε via composition
"""
from federation.server import FederationServer
from federation.client import local_training_round
from federation.utils import (
    get_trunk_weights,
    set_trunk_weights,
    compute_delta,
    apply_delta,
    save_global_weights,
    load_global_weights,
    trunk_l2_norm,
)
from federation.privacy import (
    clip_weight_delta,
    add_gaussian_noise,
    privatize_delta,
    compute_privacy_cost,
)

__all__ = [
    # Server & client
    'FederationServer',
    'local_training_round',
    # Weight utilities
    'get_trunk_weights',
    'set_trunk_weights',
    'compute_delta',
    'apply_delta',
    'save_global_weights',
    'load_global_weights',
    'trunk_l2_norm',
    # Privacy
    'clip_weight_delta',
    'add_gaussian_noise',
    'privatize_delta',
    'compute_privacy_cost',
]
