"""
Ensemble model for combining multiple classifiers
Implements voting, stacking, and weighted ensemble methods
"""
import numpy as np
import pandas as pd
import logging
import pickle
from pathlib import Path
from typing import Dict, List, Tuple
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import VotingClassifier
from sklearn.dummy import DummyClassifier
from sklearn.metrics import accuracy_score, f1_score

from config.config import ENSEMBLE_CONFIG, MODELS_DIR, get_client_paths

logger = logging.getLogger(__name__)


class EnsembleModel:
    """Ensemble model combining multiple base classifiers"""

    def __init__(self, base_classifiers: Dict, method='voting'):
        """
        Initialize ensemble model

        Args:
            base_classifiers: Dictionary of base classifiers
            method: Ensemble method ('voting', 'stacking', 'weighted')
        """
        self.base_classifiers = base_classifiers
        self.method = method
        self.ensemble_model = None
        self.weights = None
        self.meta_learner = None
        self.classes_ = None

    def fit(self, X_train: np.ndarray, y_train: np.ndarray,
           X_val: np.ndarray = None, y_val: np.ndarray = None):
        """
        Fit ensemble model

        Args:
            X_train: Training features
            y_train: Training labels
            X_val: Validation features (for meta-learner)
            y_val: Validation labels (for meta-learner)

        Returns:
            Fitted ensemble model
        """
        logger.info(f"Fitting ensemble model using {self.method} method...")

        if self.method in ('stacking', 'weighted') and (
                X_val is None or y_val is None or len(X_val) == 0):
            # Tiny clusters may have no validation rows; fall back to the training
            # rows so the meta-learner can still be fitted (in-sample, so optimistic).
            logger.warning("No validation data for this cluster; fitting the "
                           f"{self.method} meta-learner on training data instead")
            X_val, y_val = X_train, y_train

        if self.method == 'voting':
            self._fit_voting_ensemble(X_train, y_train)

        elif self.method == 'stacking':
            if X_val is None or y_val is None:
                raise ValueError("Stacking requires validation data for meta-learner")
            self._fit_stacking_ensemble(X_train, y_train, X_val, y_val)

        elif self.method == 'weighted':
            if X_val is None or y_val is None:
                raise ValueError("Weighted ensemble requires validation data for weight calculation")
            self._fit_weighted_ensemble(X_train, y_train, X_val, y_val)

        else:
            raise ValueError(f"Unsupported ensemble method: {self.method}")

        logger.info("Ensemble model fitting complete")

        return self.ensemble_model

    def _fit_voting_ensemble(self, X_train: np.ndarray, y_train: np.ndarray):
        """Fit voting ensemble"""
        voting_type = ENSEMBLE_CONFIG.get('voting_type', 'soft')

        # Create estimator list
        estimators = [(name, clf.model) for name, clf in self.base_classifiers.items()]

        # Create voting classifier
        self.ensemble_model = VotingClassifier(
            estimators=estimators,
            voting=voting_type
        )

        # Fit ensemble
        self.ensemble_model.fit(X_train, y_train)
        self.classes_ = self.ensemble_model.classes_

        logger.info(f"Voting ensemble fitted with {len(estimators)} base classifiers")

    def _fit_stacking_ensemble(self, X_train: np.ndarray, y_train: np.ndarray,
                               X_val: np.ndarray, y_val: np.ndarray):
        """Fit stacking ensemble with meta-learner"""
        # Get base model predictions on validation set
        base_predictions = []

        for name, clf in self.base_classifiers.items():
            if hasattr(clf, 'predict_proba'):
                # Use probability predictions for stacking
                pred = clf.predict_proba(X_val)
            else:
                pred = clf.predict(X_val).reshape(-1, 1)

            base_predictions.append(pred)

        # Stack predictions
        X_meta = np.hstack(base_predictions)

        # Train meta-learner
        meta_learner_type = ENSEMBLE_CONFIG.get('meta_learner', 'logistic_regression')

        if meta_learner_type != 'logistic_regression':
            raise ValueError(f"Unsupported meta-learner: {meta_learner_type}")

        if len(np.unique(y_val)) < 2:
            # Small clusters can have a single-class validation set; logistic
            # regression cannot fit that, so fall back to the majority class.
            logger.warning(
                "Validation set has only one class (%s); using majority-class "
                "meta-learner instead of logistic regression", np.unique(y_val)
            )
            self.meta_learner = DummyClassifier(strategy='most_frequent')
        else:
            self.meta_learner = LogisticRegression(max_iter=1000)

        self.meta_learner.fit(X_meta, y_val)
        self.classes_ = self.meta_learner.classes_

        logger.info(f"Stacking ensemble fitted with {len(self.base_classifiers)} base models")

    def _fit_weighted_ensemble(self, X_train: np.ndarray, y_train: np.ndarray,
                               X_val: np.ndarray, y_val: np.ndarray):
        """Fit weighted ensemble based on validation performance"""
        # Calculate weights based on validation performance
        weights = []
        performances = []

        for name, clf in self.base_classifiers.items():
            val_pred = clf.predict(X_val)
            f1 = f1_score(y_val, val_pred, average='weighted')
            weights.append(f1)
            performances.append((name, f1))

            logger.info(f"{name} - F1 Score: {f1:.4f}")

        # Normalize weights
        weights = np.array(weights)
        weights = weights / weights.sum()

        self.weights = dict(zip(self.base_classifiers.keys(), weights))

        # Get classes from first classifier
        first_clf = list(self.base_classifiers.values())[0]
        self.classes_ = first_clf.classes_

        logger.info(f"Weighted ensemble fitted. Weights: {self.weights}")

    def predict(self, X: np.ndarray) -> np.ndarray:
        """
        Predict using ensemble

        Args:
            X: Feature matrix

        Returns:
            Predictions
        """
        if self.method == 'voting':
            return self.ensemble_model.predict(X)

        elif self.method == 'stacking':
            # Get base predictions
            base_predictions = []
            for clf in self.base_classifiers.values():
                if hasattr(clf, 'predict_proba'):
                    pred = clf.predict_proba(X)
                else:
                    pred = clf.predict(X).reshape(-1, 1)
                base_predictions.append(pred)

            # Stack and predict with meta-learner
            X_meta = np.hstack(base_predictions)
            return self.meta_learner.predict(X_meta)

        elif self.method == 'weighted':
            return self._weighted_predict(X)

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        """
        Predict class probabilities

        Args:
            X: Feature matrix

        Returns:
            Probability matrix
        """
        if self.method == 'voting' and hasattr(self.ensemble_model, 'predict_proba'):
            return self.ensemble_model.predict_proba(X)

        elif self.method == 'stacking':
            # Get base predictions
            base_predictions = []
            for clf in self.base_classifiers.values():
                if hasattr(clf, 'predict_proba'):
                    pred = clf.predict_proba(X)
                else:
                    pred = clf.predict(X).reshape(-1, 1)
                base_predictions.append(pred)

            # Stack and predict with meta-learner
            X_meta = np.hstack(base_predictions)
            return self.meta_learner.predict_proba(X_meta)

        elif self.method == 'weighted':
            return self._weighted_predict_proba(X)

        else:
            raise NotImplementedError(f"predict_proba not implemented for {self.method}")

    def _weighted_predict(self, X: np.ndarray) -> np.ndarray:
        """Predict using weighted voting"""
        # Get probability predictions from all classifiers
        all_proba = []

        for name, clf in self.base_classifiers.items():
            if hasattr(clf, 'predict_proba'):
                proba = clf.predict_proba(X)
            else:
                # Convert predictions to one-hot for non-probabilistic classifiers
                pred = clf.predict(X)
                proba = np.zeros((len(pred), len(self.classes_)))
                proba[np.arange(len(pred)), pred] = 1.0

            # Weight the probabilities
            weight = self.weights[name]
            all_proba.append(proba * weight)

        # Average weighted probabilities
        avg_proba = np.sum(all_proba, axis=0)

        # Return class with highest probability
        predictions = np.argmax(avg_proba, axis=1)

        return predictions

    def _weighted_predict_proba(self, X: np.ndarray) -> np.ndarray:
        """Predict probabilities using weighted voting"""
        all_proba = []

        for name, clf in self.base_classifiers.items():
            if hasattr(clf, 'predict_proba'):
                proba = clf.predict_proba(X)
            else:
                pred = clf.predict(X)
                proba = np.zeros((len(pred), len(self.classes_)))
                proba[np.arange(len(pred)), pred] = 1.0

            weight = self.weights[name]
            all_proba.append(proba * weight)

        avg_proba = np.sum(all_proba, axis=0)

        return avg_proba

    def evaluate(self, X_test: np.ndarray, y_test: np.ndarray) -> Dict:
        """
        Evaluate ensemble model

        Args:
            X_test: Test features
            y_test: Test labels

        Returns:
            Dictionary of metrics
        """
        y_pred = self.predict(X_test)

        metrics = {
            'accuracy': accuracy_score(y_test, y_pred),
            'f1_score': f1_score(y_test, y_pred, average='weighted')
        }

        logger.info(f"Ensemble Evaluation - Accuracy: {metrics['accuracy']:.4f}, F1: {metrics['f1_score']:.4f}")

        return metrics

    def save_model(self, filepath: Path = None):
        """Save ensemble model"""
        if filepath is None:
            filepath = MODELS_DIR / f'ensemble_{self.method}.pkl'

        model_data = {
            'method': self.method,
            'base_classifiers': self.base_classifiers,
            'ensemble_model': self.ensemble_model,
            'weights': self.weights,
            'meta_learner': self.meta_learner,
            'classes': self.classes_
        }

        with open(filepath, 'wb') as f:
            pickle.dump(model_data, f)

        logger.info(f"Ensemble model saved to {filepath}")

    def load_model(self, filepath: Path = None):
        """Load ensemble model"""
        if filepath is None:
            filepath = MODELS_DIR / f'ensemble_{self.method}.pkl'

        with open(filepath, 'rb') as f:
            model_data = pickle.load(f)

        self.method = model_data['method']
        self.base_classifiers = model_data['base_classifiers']
        self.ensemble_model = model_data['ensemble_model']
        self.weights = model_data['weights']
        self.meta_learner = model_data['meta_learner']
        self.classes_ = model_data['classes']

        logger.info(f"Ensemble model loaded from {filepath}")


class ClusterEnsembleManager:
    """Manages ensemble models for each cluster"""

    def __init__(self, client_id: str = 'default'):
        self.cluster_ensembles = {}
        self.global_classes_ = None
        self.models_dir = get_client_paths(client_id)['models_dir']

    def create_cluster_ensembles(self, cluster_classifiers: Dict,
                                 method: str = None) -> Dict:
        """
        Create ensemble models for each cluster

        Args:
            cluster_classifiers: Dictionary of cluster-specific classifiers
            method: Ensemble method

        Returns:
            Dictionary of ensemble models per cluster
        """
        if method is None:
            method = ENSEMBLE_CONFIG['method']

        logger.info(f"Creating ensemble models for clusters using {method}...")

        for cluster_id, classifiers in cluster_classifiers.items():
            ensemble = EnsembleModel(classifiers, method=method)
            self.cluster_ensembles[cluster_id] = ensemble

            logger.info(f"Ensemble created for Cluster {cluster_id}")

        return self.cluster_ensembles

    def fit_all_ensembles(self, X_train_dict: Dict, y_train_dict: Dict,
                         X_val_dict: Dict = None, y_val_dict: Dict = None):
        """
        Fit all cluster ensembles

        Args:
            X_train_dict: Dictionary of training data per cluster
            y_train_dict: Dictionary of training labels per cluster
            X_val_dict: Dictionary of validation data per cluster
            y_val_dict: Dictionary of validation labels per cluster
        """
        for cluster_id, ensemble in self.cluster_ensembles.items():
            logger.info(f"Fitting ensemble for Cluster {cluster_id}...")

            X_train = X_train_dict[cluster_id]
            y_train = y_train_dict[cluster_id]

            X_val = X_val_dict.get(cluster_id) if X_val_dict else None
            y_val = y_val_dict.get(cluster_id) if y_val_dict else None

            ensemble.fit(X_train, y_train, X_val, y_val)

            # Save ensemble to client-specific path
            ensemble.save_model(self.models_dir / f'ensemble_cluster_{cluster_id}.pkl')

    def predict(self, X: np.ndarray, cluster_labels: np.ndarray) -> np.ndarray:
        """
        Predict using cluster-specific ensembles

        Args:
            X: Feature matrix
            cluster_labels: Cluster assignments

        Returns:
            Predictions (as global class indices)
        """
        # Build global classes if not already set
        if self.global_classes_ is None:
            all_classes = set()
            for ensemble in self.cluster_ensembles.values():
                all_classes.update(ensemble.classes_)
            self.global_classes_ = np.array(sorted(all_classes))

        # Use object dtype to support string class labels
        predictions = np.empty(len(X), dtype=object)

        for cluster_id, ensemble in self.cluster_ensembles.items():
            cluster_mask = cluster_labels == cluster_id

            if cluster_mask.sum() == 0:
                continue

            X_cluster = X[cluster_mask]
            cluster_predictions = ensemble.predict(X_cluster)

            # ensemble.predict() already returns the actual class labels (strings)
            # No need to map - just assign directly
            predictions[cluster_mask] = cluster_predictions

        # Restore a numeric dtype when every prediction is an integer class index
        # (object dtype breaks LabelEncoder.inverse_transform downstream)
        if all(isinstance(p, (int, np.integer)) for p in predictions):
            predictions = predictions.astype(np.int64)

        return predictions

    def predict_proba(self, X: np.ndarray, cluster_labels: np.ndarray) -> np.ndarray:
        """
        Predict probabilities using cluster-specific ensembles

        Args:
            X: Feature matrix
            cluster_labels: Cluster assignments

        Returns:
            Probability matrix
        """
        n_samples = len(X)

        # Build global classes if not already set
        if self.global_classes_ is None:
            all_classes = set()
            for ensemble in self.cluster_ensembles.values():
                all_classes.update(ensemble.classes_)
            self.global_classes_ = np.array(sorted(all_classes))

        n_classes = len(self.global_classes_)
        probabilities = np.zeros((n_samples, n_classes))

        for cluster_id, ensemble in self.cluster_ensembles.items():
            cluster_mask = cluster_labels == cluster_id

            if cluster_mask.sum() == 0:
                continue

            X_cluster = X[cluster_mask]
            cluster_proba = ensemble.predict_proba(X_cluster)

            # Map cluster classes to global class indices
            cluster_classes = ensemble.classes_
            global_indices = np.array([np.where(self.global_classes_ == c)[0][0]
                                       for c in cluster_classes])

            # Assign probabilities to correct global class positions
            probabilities[np.ix_(np.where(cluster_mask)[0], global_indices)] = cluster_proba

        return probabilities
