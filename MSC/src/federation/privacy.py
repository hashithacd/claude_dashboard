"""
Differential Privacy mechanisms for Federated Learning weight updates.

Implements the Gaussian mechanism for (ε, δ)-DP:
  1. Clip weight delta to bound L2 sensitivity
  2. Add calibrated Gaussian noise

References:
  Dwork & Roth (2014) — The Algorithmic Foundations of Differential Privacy
  Abadi et al. (2016) — Deep Learning with Differential Privacy
"""
import logging
import numpy as np
from typing import List

logger = logging.getLogger(__name__)

TrunkWeights = List[List[np.ndarray]]


def clip_weight_delta(delta: TrunkWeights, max_norm: float) -> TrunkWeights:
    """
    Clip weight delta to a global L2 norm bound.

    Bounding the L2 norm bounds the sensitivity of the subsequent
    Gaussian mechanism, which is required for a formal DP guarantee.

    Args:
        delta:    Per-layer weight delta from local training.
        max_norm: Maximum allowed L2 norm (sensitivity bound S).

    Returns:
        Clipped delta with ||delta||₂ ≤ max_norm.
    """
    total_norm = float(np.sqrt(
        sum(np.sum(w ** 2) for layer in delta for w in layer)
    ))

    if total_norm == 0.0:
        return delta

    scale = min(1.0, max_norm / total_norm)
    clipped = [[w * scale for w in layer] for layer in delta]

    if scale < 1.0:
        logger.debug(
            f"DP clip: norm {total_norm:.4f} → {total_norm * scale:.4f} "
            f"(scale={scale:.4f}, max_norm={max_norm})"
        )

    return clipped


def add_gaussian_noise(
    delta: TrunkWeights,
    sensitivity: float,
    epsilon: float,
    delta_dp: float,
) -> TrunkWeights:
    """
    Add calibrated Gaussian noise for (ε, δ)-differential privacy.

    Noise standard deviation:
        σ = sensitivity × √(2 ln(1.25 / δ)) / ε

    Args:
        delta:       Weight delta (should be clipped first).
        sensitivity: L2 sensitivity = max_norm from clipping step.
        epsilon:     Privacy budget ε > 0 (smaller = more private).
        delta_dp:    Failure probability δ (typically 1e-5).

    Returns:
        Noisy weight delta.
    """
    sigma = sensitivity * np.sqrt(2.0 * np.log(1.25 / delta_dp)) / epsilon

    noisy = [
        [w + np.random.normal(0.0, sigma, w.shape).astype(w.dtype) for w in layer]
        for layer in delta
    ]

    logger.debug(f"DP noise: σ={sigma:.6f}  (ε={epsilon}, δ={delta_dp})")
    return noisy


def privatize_delta(
    delta: TrunkWeights,
    max_norm: float,
    epsilon: float,
    delta_dp: float,
) -> TrunkWeights:
    """
    Full DP pipeline: clip → Gaussian noise.

    Convenience wrapper that applies both steps in the correct order.

    Args:
        delta:    Raw weight delta from local training.
        max_norm: Clipping bound (= L2 sensitivity).
        epsilon:  Privacy budget.
        delta_dp: Failure probability.

    Returns:
        Privatized weight delta satisfying (ε, δ)-DP.
    """
    clipped = clip_weight_delta(delta, max_norm)
    noisy = add_gaussian_noise(clipped, sensitivity=max_norm,
                               epsilon=epsilon, delta_dp=delta_dp)
    return noisy


def compute_privacy_cost(
    n_clients: int,
    n_rounds: int,
    epsilon_per_round: float,
    delta_dp: float,
) -> dict:
    """
    Estimate total privacy cost using simple composition.

    Advanced composition (Dwork et al.) gives:
        ε_total ≈ ε_round × √(2 × n_rounds × ln(1/δ))

    Returns dict with per-round and total ε estimates.
    """
    epsilon_total_basic = epsilon_per_round * n_rounds
    epsilon_total_advanced = epsilon_per_round * np.sqrt(
        2 * n_rounds * np.log(1.0 / delta_dp)
    )

    return {
        'epsilon_per_round': epsilon_per_round,
        'n_rounds': n_rounds,
        'epsilon_total_basic': epsilon_total_basic,
        'epsilon_total_advanced': epsilon_total_advanced,
        'delta_dp': delta_dp,
        'note': 'Use advanced composition for tighter accounting'
    }
