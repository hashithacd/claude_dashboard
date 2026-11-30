"""
Soft Mixture of Experts (MoE) for denial category classification.

Replaces the hard K-means → separate classifier pipeline with a fully
learned soft routing mechanism:

    Current pipeline:
        claim features → K-means cluster assignment (hard) → cluster classifier

    Soft MoE:
        claim features → Gating MLP (soft) → weighted combination of expert outputs

The gating network outputs a probability distribution over N experts.
Each expert sees every training sample but weighted by its gate probability,
so experts naturally specialise on different denial patterns without needing
pre-defined carrier cluster boundaries.

Claims near cluster boundaries benefit most: instead of being arbitrarily
assigned to one cluster's classifier, they receive a blend of predictions
from multiple relevant experts.

Training (EM-like alternating optimisation):
    Initialise:  K-means labels → pre-train gate to mimic K-means
    E-step:      gate.predict_proba(X) → soft responsibilities r_{nk}
    M-step:      each expert fits X with sample_weight = r_{nk}
    Gate update: gate re-fits to minimise classification error
    Repeat for `joint_iterations` iterations
"""
import pickle
import logging
import numpy as np
from pathlib import Path
from typing import Dict, List, Optional

from sklearn.neural_network import MLPClassifier
from sklearn.cluster import KMeans

from config.config import MOE_CONFIG

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Gating network
# ---------------------------------------------------------------------------

class GatingNetwork:
    """
    Soft gating network: maps feature vectors to routing probabilities.

    Uses sklearn MLPClassifier for simplicity — outputs a probability
    distribution over N experts via softmax (predict_proba).
    """

    def __init__(self, n_experts: int = None, hidden_dim: int = None):
        cfg = MOE_CONFIG
        self.n_experts  = n_experts  or cfg['n_experts']
        self.hidden_dim = hidden_dim or cfg['gate_hidden_dim']
        self._mlp: Optional[MLPClassifier] = None

    def fit(self, X: np.ndarray, assignments: np.ndarray,
            max_iter: int = None) -> 'GatingNetwork':
        """
        Fit gate to predict expert assignments.

        Args:
            X:           (n, d) feature matrix.
            assignments: (n,) integer expert labels (0..n_experts-1).
            max_iter:    Max MLP training iterations.
        """
        max_iter = max_iter or MOE_CONFIG['gate_init_epochs'] * 10
        self._mlp = MLPClassifier(
            hidden_layer_sizes=(self.hidden_dim, self.hidden_dim // 2),
            activation='relu',
            max_iter=max_iter,
            random_state=MOE_CONFIG['random_state'],
            early_stopping=True,
            validation_fraction=0.1,
            n_iter_no_change=10,
        )
        self._mlp.fit(X, assignments)
        return self

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        """Return (n, n_experts) soft routing probability matrix."""
        return self._mlp.predict_proba(X)

    def predict(self, X: np.ndarray) -> np.ndarray:
        """Return hard expert assignment (argmax of gate probs)."""
        return np.argmax(self.predict_proba(X), axis=1)


# ---------------------------------------------------------------------------
# Soft Mixture of Experts
# ---------------------------------------------------------------------------

class SoftMixtureOfExperts:
    """
    Soft MoE classifier using XGBoost experts and an MLP gating network.

    Usage::

        moe = SoftMixtureOfExperts(n_experts=5)
        moe.fit(X_train, y_train, X_val, y_val)
        proba = moe.predict_proba(X_test)          # (n, n_classes)
        preds = moe.predict(X_test)                # (n,)
        moe.save(path_dir)
        moe.load(path_dir)
    """

    def __init__(self, n_experts: int = None):
        cfg = MOE_CONFIG
        self.n_experts = n_experts or cfg['n_experts']
        self.gate: Optional[GatingNetwork] = None
        self.experts: List = []       # one XGBoost classifier per expert
        self.classes_: Optional[np.ndarray] = None
        self._label_mapping: Optional[Dict] = None
        self._inv_label_mapping: Optional[Dict] = None

    # ------------------------------------------------------------------
    # Training
    # ------------------------------------------------------------------

    def fit(self,
            X: np.ndarray,
            y: np.ndarray,
            X_val: np.ndarray = None,
            y_val: np.ndarray = None) -> 'SoftMixtureOfExperts':
        """
        Train gating network and XGBoost expert models via EM-like alternation.

        Phase 1 — Gate initialisation:
            K-means labels → MLP gate learns initial routing

        Phase 2 — Alternating optimisation:
            E-step: gate.predict_proba(X) → soft responsibilities
            M-step: each expert fits X with sample_weight = responsibility_k
            Gate update: assign each sample to its best expert, re-fit gate

        Args:
            X:     (n, d) training feature matrix (float).
            y:     (n,) integer-encoded denial categories.
            X_val: Optional validation features (for future early stopping).
            y_val: Optional validation labels.
        """
        import xgboost as xgb

        cfg = MOE_CONFIG
        self.classes_ = np.unique(y)
        n_classes = len(self.classes_)

        # XGBoost requires 0-indexed consecutive labels
        self._label_mapping = {orig: idx for idx, orig in enumerate(self.classes_)}
        self._inv_label_mapping = {idx: orig for orig, idx in self._label_mapping.items()}
        y_mapped = np.array([self._label_mapping[yi] for yi in y])

        logger.info(
            f"SoftMoE: {self.n_experts} experts, {n_classes} classes, "
            f"{len(X)} training samples"
        )

        # -----------------------------------------------------------
        # Phase 1: Initialise gate with K-means cluster assignments
        # -----------------------------------------------------------
        logger.info("Phase 1: Gate initialisation via K-means...")
        km = KMeans(
            n_clusters=self.n_experts,
            random_state=cfg['random_state'],
            n_init=10
        )
        init_assignments = km.fit_predict(X)

        self.gate = GatingNetwork(n_experts=self.n_experts)
        self.gate.fit(X, init_assignments, max_iter=cfg['gate_init_epochs'] * 10)

        # -----------------------------------------------------------
        # Phase 2: EM-like alternating optimisation
        # -----------------------------------------------------------
        logger.info(f"Phase 2: {cfg['joint_iterations']} EM iterations...")

        for iteration in range(cfg['joint_iterations']):
            # E-step: compute soft gate probabilities
            gate_probs = self.gate.predict_proba(X)   # (n, n_experts)

            # M-step: train each expert weighted by its responsibility
            self.experts = []
            for k in range(self.n_experts):
                weights = gate_probs[:, k].astype(np.float32)

                # Only train on samples with non-trivial weight
                mask = weights >= cfg['min_expert_weight']
                if mask.sum() < 5:
                    mask = np.ones(len(X), dtype=bool)

                expert = xgb.XGBClassifier(
                    n_estimators=cfg['expert_n_estimators'],
                    max_depth=cfg['expert_max_depth'],
                    learning_rate=0.1,
                    tree_method='hist',
                    random_state=cfg['random_state'] + k,
                    eval_metric='mlogloss',
                    use_label_encoder=False,
                    verbosity=0,
                )
                expert.fit(
                    X[mask], y_mapped[mask],
                    sample_weight=weights[mask],
                )
                self.experts.append(expert)

            # Gate update: assign each sample to the expert that classified it best
            expert_preds = np.array([e.predict(X) for e in self.experts])  # (K, n)
            correct = (expert_preds == y_mapped.reshape(1, -1)).astype(float)
            best_expert = np.argmax(correct, axis=0)   # (n,) hard best-expert label

            self.gate.fit(X, best_expert)

            if (iteration + 1) % 5 == 0 or iteration == 0:
                gate_acc = np.mean(self.gate.predict(X) == best_expert)
                logger.info(
                    f"  Iteration {iteration + 1}/{cfg['joint_iterations']} "
                    f"gate_acc={gate_acc:.4f}"
                )

        logger.info("SoftMoE training complete")
        return self

    # ------------------------------------------------------------------
    # Inference
    # ------------------------------------------------------------------

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        """
        Soft-weighted combination of expert probability outputs.

        P(y | x) = Σ_k gate_k(x) × expert_k_P(y | x)

        Returns:
            (n, n_classes) probability matrix (rows sum to 1).
        """
        if not self.experts:
            raise RuntimeError("Model not fitted. Call fit() first.")

        gate_probs = self.gate.predict_proba(X)   # (n, n_experts)

        # Expert probability matrices: list of (n, n_classes)
        expert_probas = np.stack(
            [e.predict_proba(X) for e in self.experts], axis=0
        )   # (n_experts, n, n_classes)

        # Weighted sum: gate_probs (n, K) × expert_probas (K, n, C) → (n, C)
        combined = np.einsum('nk,knc->nc', gate_probs, expert_probas)
        return combined

    def predict(self, X: np.ndarray) -> np.ndarray:
        """
        Predict denial category index for each sample.
        Returns indices in the original label space (pre-mapping).
        """
        probas = self.predict_proba(X)
        mapped_preds = np.argmax(probas, axis=1)
        return np.array([self._inv_label_mapping[p] for p in mapped_preds])

    def predict_expert_assignments(self, X: np.ndarray) -> np.ndarray:
        """Return soft gate weights (n, n_experts) for interpretability."""
        return self.gate.predict_proba(X)

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def save(self, dirpath: Path) -> None:
        """Save all components to dirpath/moe_{component}.pkl"""
        dirpath = Path(dirpath)
        dirpath.mkdir(parents=True, exist_ok=True)

        with open(dirpath / 'moe_gate.pkl', 'wb') as f:
            pickle.dump(self.gate, f)
        with open(dirpath / 'moe_experts.pkl', 'wb') as f:
            pickle.dump(self.experts, f)
        with open(dirpath / 'moe_meta.pkl', 'wb') as f:
            pickle.dump({
                'n_experts': self.n_experts,
                'classes_': self.classes_,
                'label_mapping': self._label_mapping,
                'inv_label_mapping': self._inv_label_mapping,
            }, f)

        logger.info(f"SoftMoE saved to {dirpath}")

    def load(self, dirpath: Path) -> 'SoftMixtureOfExperts':
        """Load all components from dirpath."""
        dirpath = Path(dirpath)

        with open(dirpath / 'moe_gate.pkl', 'rb') as f:
            self.gate = pickle.load(f)
        with open(dirpath / 'moe_experts.pkl', 'rb') as f:
            self.experts = pickle.load(f)
        with open(dirpath / 'moe_meta.pkl', 'rb') as f:
            meta = pickle.load(f)

        self.n_experts = meta['n_experts']
        self.classes_ = meta['classes_']
        self._label_mapping = meta['label_mapping']
        self._inv_label_mapping = meta['inv_label_mapping']

        logger.info(f"SoftMoE loaded from {dirpath}")
        return self
