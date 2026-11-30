"""
Conformal Prediction for healthcare claims denial classification.

Replaces the raw softmax confidence score with statistically valid
prediction SETS that carry a formal marginal coverage guarantee:

    P(y_true ∈ C(x)) >= 1 - alpha

where alpha is the user-specified significance level (default 0.1 → 90% coverage).

This is a distribution-free guarantee — it holds regardless of the true
data distribution and regardless of whether the underlying model is
well-calibrated. In a healthcare decision-support context this is critical:
a raw softmax of 0.72 is an overconfident single-point claim; a conformal
set of {AUTH_DENIAL, MEDICAL_NECESSITY} is a statement backed by statistics.

Method: Inductive Conformal Prediction (Papadopoulos et al., 2002)
Nonconformity score: alpha_i = 1 - p(y_i | x_i)   (softmax probability of true class)

Reference: Angelopoulos & Bates, "A Gentle Introduction to Conformal Prediction
           and Distribution-Free Uncertainty Quantification", 2021.
"""
import pickle
import logging
import numpy as np
import pandas as pd
from pathlib import Path
from typing import List, Optional

from config.config import CONFORMAL_CONFIG

logger = logging.getLogger(__name__)


class ConformalPredictor:
    """
    Inductive Conformal Predictor for multi-class denial category prediction.

    Workflow::

        predictor = ConformalPredictor(significance=0.1)   # 90% coverage
        predictor.calibrate(cal_probas, cal_labels)         # fit threshold
        sets = predictor.predict_set(test_probas)           # list of class idx sets
        df = predictor.predict_with_sets(test_probas, label_encoder)

        # Verify empirical coverage on held-out data
        cov = predictor.coverage(heldout_probas, heldout_labels)  # should be >= 0.9
        eff = predictor.efficiency(heldout_probas)  # avg set size (smaller = better)
    """

    def __init__(self, significance: float = None):
        """
        Args:
            significance: Error rate alpha. Coverage guarantee = 1 - alpha.
                         Default 0.1 → 90% coverage.
        """
        self.alpha = significance if significance is not None \
            else CONFORMAL_CONFIG['significance']
        self.threshold: Optional[float] = None

    # ------------------------------------------------------------------
    # Calibration
    # ------------------------------------------------------------------

    def calibrate(self,
                  cal_probas: np.ndarray,
                  cal_labels: np.ndarray) -> 'ConformalPredictor':
        """
        Compute the nonconformity threshold from a calibration set.

        Uses the finite-sample corrected quantile:
            q = ceil((n+1)(1-alpha)) / n

        which guarantees marginal coverage even for small calibration sets.

        Args:
            cal_probas: (n_cal, n_classes) softmax probability matrix.
            cal_labels: (n_cal,) integer true class indices.
        """
        n = len(cal_labels)
        if n < 10:
            logger.warning(
                f"Calibration set is small ({n} samples) — "
                f"coverage guarantee may be loose"
            )

        # Nonconformity score = 1 - p(y_true | x)
        nc_scores = 1.0 - cal_probas[np.arange(n), cal_labels]

        # Finite-sample corrected quantile level
        q_level = min(1.0, np.ceil((n + 1) * (1.0 - self.alpha)) / n)
        self.threshold = float(np.quantile(nc_scores, q_level))

        logger.info(
            f"Conformal calibration: n={n}, alpha={self.alpha}, "
            f"q_level={q_level:.4f}, threshold={self.threshold:.4f}"
        )
        return self

    # ------------------------------------------------------------------
    # Prediction sets
    # ------------------------------------------------------------------

    def predict_set(self, probas: np.ndarray) -> List[List[int]]:
        """
        Return a prediction set (list of class indices) for each sample.

        A class y is included in C(x) when:
            1 - p(y | x) <= threshold   ⟺   p(y | x) >= 1 - threshold

        The set is guaranteed to contain y_true with probability >= 1 - alpha.

        Args:
            probas: (n, n_classes) softmax probability matrix.

        Returns:
            List of n lists, each containing the class indices in the set.
        """
        if self.threshold is None:
            raise RuntimeError("Call calibrate() before predict_set()")

        cutoff = 1.0 - self.threshold
        return [list(np.where(row >= cutoff)[0]) for row in probas]

    def predict_with_sets(self,
                          probas: np.ndarray,
                          label_encoder=None) -> pd.DataFrame:
        """
        Return a DataFrame with point prediction, confidence, conformal set,
        and set size per claim.

        Args:
            probas:        (n, n_classes) softmax probability matrix.
            label_encoder: Optional sklearn LabelEncoder to decode indices
                           into denial category strings.

        Returns:
            DataFrame with columns: predicted_class_idx, confidence,
            prediction_set_indices, set_size, [predicted_category],
            [prediction_set] (if label_encoder provided).
        """
        sets = self.predict_set(probas)
        point_preds = np.argmax(probas, axis=1)
        confidences = np.max(probas, axis=1)

        result = {
            'predicted_class_idx': point_preds,
            'confidence': confidences,
            'prediction_set_indices': sets,
            'set_size': [len(s) for s in sets],
        }

        if label_encoder is not None:
            result['predicted_category'] = label_encoder.inverse_transform(point_preds)
            result['prediction_set'] = [
                list(label_encoder.inverse_transform(np.array(s)))
                if s else []
                for s in sets
            ]
            result['is_certain'] = [len(s) == 1 for s in sets]

        return pd.DataFrame(result)

    # ------------------------------------------------------------------
    # Evaluation metrics
    # ------------------------------------------------------------------

    def coverage(self, probas: np.ndarray, true_labels: np.ndarray) -> float:
        """
        Empirical coverage: fraction of samples where y_true ∈ C(x).
        Should be >= 1 - alpha if calibration set was representative.

        Args:
            probas:      (n, n_classes) probability matrix.
            true_labels: (n,) integer true class indices.
        """
        sets = self.predict_set(probas)
        covered = sum(true_labels[i] in s for i, s in enumerate(sets))
        cov = covered / len(true_labels)
        logger.info(
            f"Empirical coverage: {cov:.4f} (guaranteed >= {1 - self.alpha:.4f})"
        )
        return cov

    def efficiency(self, probas: np.ndarray) -> float:
        """
        Average prediction set size. Smaller = more informative predictions.
        Size 1 = certain (equivalent to point prediction).
        Size n_classes = uninformative (includes all classes).
        """
        sets = self.predict_set(probas)
        eff = float(np.mean([len(s) for s in sets]))
        logger.info(f"Average prediction set size: {eff:.2f}")
        return eff

    def singleton_rate(self, probas: np.ndarray) -> float:
        """Fraction of samples with a singleton prediction set (model is certain)."""
        sets = self.predict_set(probas)
        rate = float(np.mean([len(s) == 1 for s in sets]))
        logger.info(f"Singleton rate: {rate:.4f}")
        return rate

    def summary(self, probas: np.ndarray, true_labels: np.ndarray) -> dict:
        """Full evaluation summary: coverage, efficiency, singleton rate."""
        return {
            'significance': self.alpha,
            'target_coverage': 1.0 - self.alpha,
            'empirical_coverage': self.coverage(probas, true_labels),
            'avg_set_size': self.efficiency(probas),
            'singleton_rate': self.singleton_rate(probas),
            'threshold': self.threshold,
        }

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'wb') as f:
            pickle.dump({'threshold': self.threshold, 'alpha': self.alpha}, f)
        logger.info(f"ConformalPredictor saved → {path}")

    def load(self, path: Path) -> 'ConformalPredictor':
        with open(path, 'rb') as f:
            state = pickle.load(f)
        self.threshold = state['threshold']
        self.alpha = state['alpha']
        logger.info(
            f"ConformalPredictor loaded ← {path}  "
            f"(alpha={self.alpha}, threshold={self.threshold:.4f})"
        )
        return self
