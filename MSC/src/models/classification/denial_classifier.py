"""
Denial category classification module
Implements carrier-specific multi-class classification models with GPU acceleration
"""
import os
os.environ['TF_CPP_MIN_LOG_LEVEL'] = '2'  # Reduce TensorFlow logging
os.environ['TF_ENABLE_ONEDNN_OPTS'] = '0'  # Disable oneDNN custom operations

import numpy as np
import pandas as pd
import logging
import pickle
from pathlib import Path
from typing import Dict, Tuple, List

from sklearn.model_selection import cross_val_score, GridSearchCV
from sklearn.impute import SimpleImputer
from sklearn.metrics import (
    accuracy_score, precision_score, recall_score, f1_score,
    classification_report, confusion_matrix
)
import matplotlib.pyplot as plt
import seaborn as sns

# GPU-accelerated libraries
import xgboost as xgb
import lightgbm as lgb
import tensorflow as tf
from tensorflow import keras
from tensorflow.keras import layers

from config.config import CLASSIFICATION_CONFIG, MODELS_DIR, get_client_paths
from database.database import db_manager
from database.models import ModelMetadata

logger = logging.getLogger(__name__)


def xgb_cuda_available() -> bool:
    """True if XGBoost can train on CUDA (independent of TensorFlow's GPU support)."""
    try:
        xgb.XGBClassifier(n_estimators=1, device='cuda', tree_method='hist').fit(
            np.zeros((4, 2), dtype=np.float32), np.array([0, 1, 0, 1]))
        return True
    except Exception:
        return False



def compute_sample_weights(y):
    """Per-sample weights to counter class imbalance.

    Mode comes from env CLASS_WEIGHT_MODE: 'none' (default), 'sqrt'
    (inverse sqrt frequency, milder) or 'balanced' (inverse frequency).
    Returns None when no weighting is requested.
    """
    mode = os.environ.get('CLASS_WEIGHT_MODE', 'none').lower()
    if mode == 'none':
        return None
    y = np.asarray(y)
    classes, inv, counts = np.unique(y, return_inverse=True, return_counts=True)
    w = len(y) / (len(classes) * counts.astype(float))
    if mode == 'sqrt':
        w = np.sqrt(w)
    elif mode != 'balanced':
        raise ValueError(f"Unknown CLASS_WEIGHT_MODE: {mode}")
    sw = w[inv]
    return sw * (len(y) / sw.sum())   # keep the mean weight at 1

class DenialClassifier:
    """Multi-class classifier for denial category prediction"""

    def __init__(self, model_type='random_forest', cluster_id=None, models_dir=None):
        """
        Initialize denial classifier

        Args:
            model_type: Type of model ('random_forest', 'gradient_boosting', 'neural_network')
            cluster_id: Optional cluster ID for cluster-specific models
            models_dir: Directory to save/load models (defaults to global MODELS_DIR)
        """
        self.model_type = model_type
        self.cluster_id = cluster_id
        self.models_dir = models_dir or MODELS_DIR
        self.model = None
        self.feature_names = None
        self.classes_ = None
        self.metrics = {}
        self.imputer = SimpleImputer(strategy='mean')  # Handle NaN values
        self.imputer_fitted = False
        self.label_mapping = None  # For XGBoost/LightGBM label remapping
        self.inverse_label_mapping = None

    def build_model(self):
        """Build GPU-accelerated classification model"""
        logger.info(f"Building {self.model_type} model with GPU acceleration...")

        # Check GPU availability
        gpu_available = len(tf.config.list_physical_devices('GPU')) > 0
        if gpu_available:
            logger.info(f"GPU detected: {tf.config.list_physical_devices('GPU')}")
        else:
            logger.warning("No GPU detected, falling back to CPU")

        if self.model_type == 'random_forest':
            # Use XGBoost Random Forest with GPU support
            rf_params = CLASSIFICATION_CONFIG['rf_params'].copy()
            self.model = xgb.XGBClassifier(
                n_estimators=rf_params.get('n_estimators', 100),
                max_depth=rf_params.get('max_depth', 10),
                learning_rate=0.1,
                tree_method='hist',  # Use 'hist' for CPU, or 'gpu_hist' if CUDA available
                device='cuda' if xgb_cuda_available() else 'cpu',
                random_state=rf_params.get('random_state', 42),
                n_jobs=-1,
                enable_categorical=False
            )
        elif self.model_type == 'gradient_boosting':
            # Use LightGBM with GPU support
            gb_params = CLASSIFICATION_CONFIG['gb_params'].copy()
            self.model = lgb.LGBMClassifier(
                n_estimators=gb_params.get('n_estimators', 100),
                max_depth=gb_params.get('max_depth', 10),
                learning_rate=gb_params.get('learning_rate', 0.1),
                device='cpu',  # pip LightGBM wheels have no GPU build
                gpu_use_dp=False,  # Use single precision for faster training
                random_state=CLASSIFICATION_CONFIG['random_state'],
                n_jobs=-1,
                verbose=-1
            )
        elif self.model_type == 'neural_network':
            # Build model later when we know the input shape and number of classes
            self.model = None  # Will be built in train() method
        else:
            raise ValueError(f"Unsupported model type: {self.model_type}")

        return self.model

    def train(self, X_train: np.ndarray, y_train: np.ndarray,
             X_val: np.ndarray = None, y_val: np.ndarray = None):
        """
        Train classification model with GPU acceleration

        Args:
            X_train: Training features
            y_train: Training labels
            X_val: Validation features
            y_val: Validation labels

        Returns:
            Trained model
        """
        logger.info(f"Training {self.model_type} model with GPU acceleration...")

        # Small clusters can end up with no validation rows; treat as "no validation"
        if X_val is not None and len(X_val) == 0:
            logger.warning("Empty validation set for this cluster; skipping validation")
            X_val, y_val = None, None

        # Store feature names if provided
        if isinstance(X_train, pd.DataFrame):
            self.feature_names = X_train.columns.tolist()
            X_train = X_train.values

        if isinstance(X_val, pd.DataFrame):
            X_val = X_val.values

        # Handle NaN values
        try:
            X_train = np.asarray(X_train, dtype=np.float32)  # Use float32 for GPU efficiency
            if np.isnan(X_train).any():
                logger.warning("NaN values detected in training data. Imputing with mean...")
                X_train = self.imputer.fit_transform(X_train)
                self.imputer_fitted = True
            if X_val is not None:
                X_val = np.asarray(X_val, dtype=np.float32)
                if self.imputer_fitted:
                    X_val = self.imputer.transform(X_val)
        except (ValueError, TypeError) as e:
            logger.warning(f"Could not convert data to float or check for NaN: {e}")

        # For Neural Network, build the model now that we know input shape and classes
        if self.model_type == 'neural_network':
            n_features = X_train.shape[1]

            # Neural Network also requires consecutive integer labels
            # Create mapping if labels are not consecutive
            unique_labels = np.unique(y_train)
            self.classes_ = unique_labels
            n_classes = len(unique_labels)

            if not np.array_equal(unique_labels, np.arange(len(unique_labels))):
                # Labels are not consecutive, create mapping
                self.label_mapping = {label: idx for idx, label in enumerate(unique_labels)}
                self.inverse_label_mapping = {idx: label for label, idx in self.label_mapping.items()}

                # Remap labels
                y_train_remapped = np.array([self.label_mapping[label] for label in y_train])
                if y_val is not None:
                    y_val_remapped = np.array([self.label_mapping[label] for label in y_val])
                else:
                    y_val_remapped = None
            else:
                y_train_remapped = y_train
                y_val_remapped = y_val if y_val is not None else None

            # Build Keras model with GPU support
            nn_params = CLASSIFICATION_CONFIG['nn_params']
            model = keras.Sequential([
                layers.Input(shape=(n_features,)),
                layers.Dense(nn_params['hidden_layers'][0], activation=nn_params['activation']),
                layers.Dropout(0.3),
                layers.Dense(nn_params['hidden_layers'][1], activation=nn_params['activation']),
                layers.Dropout(0.3),
                layers.Dense(n_classes, activation='softmax')
            ])

            model.compile(
                optimizer=keras.optimizers.Adam(learning_rate=nn_params['learning_rate']),
                loss='sparse_categorical_crossentropy',
                metrics=['accuracy']
            )

            # Train with early stopping
            early_stopping = keras.callbacks.EarlyStopping(
                monitor='val_loss' if X_val is not None else 'loss',
                patience=10,
                restore_best_weights=True
            )

            validation_data = (X_val, y_val_remapped) if X_val is not None and y_val_remapped is not None else None

            history = model.fit(
                X_train, y_train_remapped,
                sample_weight=compute_sample_weights(y_train_remapped),
                epochs=nn_params['epochs'],
                batch_size=512,
                validation_data=validation_data,
                callbacks=[early_stopping],
                verbose=1
            )

            self.model = model

            # Calculate metrics - map predictions back to original labels
            train_pred_remapped = np.argmax(self.model.predict(X_train, verbose=0), axis=1)
            if self.inverse_label_mapping:
                train_pred = np.array([self.inverse_label_mapping[pred] for pred in train_pred_remapped])
            else:
                train_pred = train_pred_remapped

            train_metrics = self._calculate_metrics(y_train, train_pred, prefix='train')
            logger.info(f"Training accuracy: {train_metrics['train_accuracy']:.4f}")

            if X_val is not None and y_val is not None:
                val_pred_remapped = np.argmax(self.model.predict(X_val, verbose=0), axis=1)
                if self.inverse_label_mapping:
                    val_pred = np.array([self.inverse_label_mapping[pred] for pred in val_pred_remapped])
                else:
                    val_pred = val_pred_remapped

                val_metrics = self._calculate_metrics(y_val, val_pred, prefix='val')
                self.metrics.update(val_metrics)
                logger.info(f"Validation accuracy: {val_metrics['val_accuracy']:.4f}")

            self.metrics.update(train_metrics)

        else:
            # Build model if not already built (for XGBoost and LightGBM)
            if self.model is None:
                self.build_model()

            # XGBoost and LightGBM require consecutive integer labels
            # Create mapping if labels are not consecutive
            unique_labels = np.unique(y_train)
            self.classes_ = unique_labels

            if not np.array_equal(unique_labels, np.arange(len(unique_labels))):
                # Labels are not consecutive, create mapping
                self.label_mapping = {label: idx for idx, label in enumerate(unique_labels)}
                self.inverse_label_mapping = {idx: label for label, idx in self.label_mapping.items()}

                # Remap labels
                y_train_remapped = np.array([self.label_mapping[label] for label in y_train])
                if y_val is not None:
                    y_val_remapped = np.array([self.label_mapping[label] for label in y_val])
            else:
                y_train_remapped = y_train
                y_val_remapped = y_val if y_val is not None else None

            # Fit model
            if len(unique_labels) < 2:
                # Single-class cluster: boosting objectives are undefined
                # (XGBoost base_score error), so use a majority-class model.
                logger.warning(
                    f"{self.model_type}: only one class in training data "
                    f"({unique_labels}); using majority-class model"
                )
                from sklearn.dummy import DummyClassifier
                self.model = DummyClassifier(strategy='most_frequent')
                self.model.fit(X_train, y_train_remapped)
            elif X_val is not None and y_val_remapped is not None:
                # Use validation set for early stopping
                if self.model_type == 'random_forest':
                    # No early stopping is configured for XGBoost, and an eval_set
                    # with unseen/single-class labels yields NaN metrics, so skip it.
                    self.model.fit(X_train, y_train_remapped,
                                   sample_weight=compute_sample_weights(y_train_remapped))
                elif self.model_type == 'gradient_boosting':
                    self.model.fit(
                        X_train, y_train_remapped,
                        sample_weight=compute_sample_weights(y_train_remapped),
                        eval_set=[(X_val, y_val_remapped)],
                        callbacks=[lgb.early_stopping(stopping_rounds=10, verbose=False)]
                    )
            else:
                self.model.fit(X_train, y_train_remapped,
                               sample_weight=compute_sample_weights(y_train_remapped))

            # Evaluate on training set
            train_pred_remapped = self.model.predict(X_train)
            # Map predictions back to original labels
            if self.inverse_label_mapping:
                train_pred = np.array([self.inverse_label_mapping[pred] for pred in train_pred_remapped])
            else:
                train_pred = train_pred_remapped

            train_metrics = self._calculate_metrics(y_train, train_pred, prefix='train')
            logger.info(f"Training accuracy: {train_metrics['train_accuracy']:.4f}")

            # Evaluate on validation set if provided
            if X_val is not None and y_val is not None:
                val_pred_remapped = self.model.predict(X_val)
                # Map predictions back to original labels
                if self.inverse_label_mapping:
                    val_pred = np.array([self.inverse_label_mapping[pred] for pred in val_pred_remapped])
                else:
                    val_pred = val_pred_remapped

                val_metrics = self._calculate_metrics(y_val, val_pred, prefix='val')
                self.metrics.update(val_metrics)
                logger.info(f"Validation accuracy: {val_metrics['val_accuracy']:.4f}")

            self.metrics.update(train_metrics)

        return self.model

    def predict(self, X: np.ndarray) -> np.ndarray:
        """
        Predict denial categories

        Args:
            X: Feature matrix

        Returns:
            Predicted labels
        """
        if isinstance(X, pd.DataFrame):
            X = X.values

        # Handle NaN values if imputer was fitted
        if self.imputer_fitted:
            X = np.asarray(X, dtype=np.float32)
            X = self.imputer.transform(X)

        if self.model_type == 'neural_network':
            # For Keras models, predict returns probabilities
            predictions = np.argmax(self.model.predict(X, verbose=0), axis=1)
            # Map predictions back to original labels if remapping was used
            if self.inverse_label_mapping:
                predictions = np.array([self.inverse_label_mapping[pred] for pred in predictions])
        else:
            predictions = self.model.predict(X)
            # Map predictions back to original labels if remapping was used
            if self.inverse_label_mapping:
                predictions = np.array([self.inverse_label_mapping[pred] for pred in predictions])

        return predictions

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        """
        Predict class probabilities

        Args:
            X: Feature matrix

        Returns:
            Probability matrix (columns correspond to self.classes_)
        """
        if isinstance(X, pd.DataFrame):
            X = X.values

        # Handle NaN values if imputer was fitted
        if self.imputer_fitted:
            X = np.asarray(X, dtype=np.float32)
            X = self.imputer.transform(X)

        if self.model_type == 'neural_network':
            return self.model.predict(X, verbose=0)
        else:
            # For XGBoost/LightGBM, probabilities are in remapped label order
            # No need to remap probabilities, just ensure classes_ is set correctly
            return self.model.predict_proba(X)

    def _calculate_metrics(self, y_true: np.ndarray, y_pred: np.ndarray,
                          prefix: str = '') -> Dict:
        """Calculate classification metrics"""
        metrics = {
            f'{prefix}_accuracy': accuracy_score(y_true, y_pred),
            f'{prefix}_precision': precision_score(y_true, y_pred, average='weighted', zero_division=0),
            f'{prefix}_recall': recall_score(y_true, y_pred, average='weighted', zero_division=0),
            f'{prefix}_f1': f1_score(y_true, y_pred, average='weighted', zero_division=0)
        }

        return metrics

    def evaluate(self, X_test: np.ndarray, y_test: np.ndarray) -> Dict:
        """
        Evaluate model on test set

        Args:
            X_test: Test features
            y_test: Test labels

        Returns:
            Dictionary of metrics
        """
        logger.info("Evaluating model on test set...")

        y_pred = self.predict(X_test)
        test_metrics = self._calculate_metrics(y_test, y_pred, prefix='test')

        # Generate classification report
        report = classification_report(y_test, y_pred, zero_division=0)
        logger.info(f"\nClassification Report:\n{report}")

        # Confusion matrix
        cm = confusion_matrix(y_test, y_pred)

        test_metrics['classification_report'] = report
        test_metrics['confusion_matrix'] = cm

        self.metrics.update(test_metrics)

        return test_metrics

    def get_feature_importance(self, top_n: int = 20) -> pd.DataFrame:
        """
        Get feature importance (for tree-based models)

        Args:
            top_n: Number of top features to return

        Returns:
            DataFrame with feature importance
        """
        if not hasattr(self.model, 'feature_importances_'):
            logger.warning(f"{self.model_type} doesn't support feature importance")
            return None

        importance = self.model.feature_importances_

        if self.feature_names is None:
            feature_names = [f'feature_{i}' for i in range(len(importance))]
        else:
            feature_names = self.feature_names

        importance_df = pd.DataFrame({
            'feature': feature_names,
            'importance': importance
        }).sort_values('importance', ascending=False).head(top_n)

        return importance_df

    def plot_confusion_matrix(self, X_test: np.ndarray, y_test: np.ndarray,
                             save_path: Path = None):
        """
        Plot confusion matrix

        Args:
            X_test: Test features
            y_test: Test labels
            save_path: Path to save plot
        """
        y_pred = self.predict(X_test)
        cm = confusion_matrix(y_test, y_pred)

        plt.figure(figsize=(10, 8))
        sns.heatmap(cm, annot=True, fmt='d', cmap='Blues')
        plt.xlabel('Predicted')
        plt.ylabel('Actual')
        plt.title(f'Confusion Matrix - {self.model_type}')

        if save_path:
            plt.savefig(save_path, dpi=300, bbox_inches='tight')
            logger.info(f"Confusion matrix saved to {save_path}")

        plt.close()

    def save_model(self, filepath: Path = None):
        """Save model to file"""
        if filepath is None:
            model_name = f"{self.model_type}"
            if self.cluster_id is not None:
                model_name += f"_cluster_{self.cluster_id}"
            filepath = self.models_dir / f"{model_name}.pkl"

        if self.model_type == 'neural_network':
            # Save Keras model separately
            keras_filepath = str(filepath).replace('.pkl', '.keras')
            self.model.save(keras_filepath)

            # Save metadata without the model
            model_data = {
                'model_type': self.model_type,
                'cluster_id': self.cluster_id,
                'keras_model_path': keras_filepath,
                'feature_names': self.feature_names,
                'classes': self.classes_,
                'metrics': self.metrics,
                'imputer': self.imputer if self.imputer_fitted else None,
                'imputer_fitted': self.imputer_fitted,
                'label_mapping': self.label_mapping,
                'inverse_label_mapping': self.inverse_label_mapping
            }
        else:
            model_data = {
                'model_type': self.model_type,
                'cluster_id': self.cluster_id,
                'model': self.model,
                'feature_names': self.feature_names,
                'classes': self.classes_,
                'metrics': self.metrics,
                'imputer': self.imputer if self.imputer_fitted else None,
                'imputer_fitted': self.imputer_fitted,
                'label_mapping': self.label_mapping,
                'inverse_label_mapping': self.inverse_label_mapping
            }

        with open(filepath, 'wb') as f:
            pickle.dump(model_data, f)

        logger.info(f"Model saved to {filepath}")

        # Save to database
        self._save_metadata_to_database(filepath)

    def load_model(self, filepath: Path = None):
        """Load model from file"""
        if filepath is None:
            model_name = f"{self.model_type}"
            if self.cluster_id is not None:
                model_name += f"_cluster_{self.cluster_id}"
            filepath = self.models_dir / f"{model_name}.pkl"

        with open(filepath, 'rb') as f:
            model_data = pickle.load(f)

        self.model_type = model_data['model_type']
        self.cluster_id = model_data['cluster_id']
        self.feature_names = model_data['feature_names']
        self.classes_ = model_data['classes']
        self.metrics = model_data['metrics']
        self.imputer = model_data.get('imputer')
        self.imputer_fitted = model_data.get('imputer_fitted', False)
        self.label_mapping = model_data.get('label_mapping')
        self.inverse_label_mapping = model_data.get('inverse_label_mapping')

        if self.model_type == 'neural_network':
            # Load Keras model
            keras_filepath = model_data['keras_model_path']
            self.model = keras.models.load_model(keras_filepath)
        else:
            self.model = model_data['model']

        logger.info(f"Model loaded from {filepath}")

    def _save_metadata_to_database(self, model_path: Path):
        """Save model metadata to database"""
        try:
            with db_manager.session_scope() as session:
                metadata = ModelMetadata(
                    model_name=self.model_type,
                    model_type='classification',
                    model_version='1.0',
                    accuracy=self.metrics.get('val_accuracy', 0),
                    precision=self.metrics.get('val_precision', 0),
                    recall=self.metrics.get('val_recall', 0),
                    f1_score=self.metrics.get('val_f1', 0),
                    model_path=str(model_path),
                    cluster_id=self.cluster_id,
                    is_active=True
                )
                session.add(metadata)

                logger.info("Model metadata saved to database")

        except Exception as e:
            logger.error(f"Error saving model metadata: {e}")


def _train_single_cluster(args):
    """
    Helper function to train models for a single cluster (for multiprocessing)

    Args:
        args: Tuple of (cluster_id, X_train, y_train, X_val, y_val, model_types)

    Returns:
        Tuple of (cluster_id, cluster_models)
    """
    cluster_id, X_train, y_train, X_val, y_val, model_types, models_dir = args

    logger.info(f"\n{'='*50}")
    logger.info(f"Training models for Cluster {cluster_id}")
    logger.info(f"{'='*50}")
    logger.info(f"Cluster {cluster_id} - Training samples: {len(X_train)}")

    cluster_models = {}
    for model_type in model_types:
        logger.info(f"\nTraining {model_type} for Cluster {cluster_id}...")

        classifier = DenialClassifier(
            model_type=model_type,
            cluster_id=cluster_id,
            models_dir=models_dir
        )

        classifier.train(X_train, y_train, X_val, y_val)

        # Save model
        classifier.save_model()

        cluster_models[model_type] = classifier

    return cluster_id, cluster_models


class ClusterSpecificClassifierTrainer:
    """Trains separate classifiers for each carrier cluster with multiprocessing support"""

    def __init__(self, use_multiprocessing=True, n_jobs=-1, client_id: str = 'default'):
        """
        Initialize trainer

        Args:
            use_multiprocessing: Whether to use multiprocessing for parallel training
            n_jobs: Number of parallel jobs (-1 for all CPUs, 1 for sequential)
            client_id: Client identifier for model path isolation
        """
        self.classifiers = {}
        self.cluster_ids = []
        self.use_multiprocessing = use_multiprocessing
        self.n_jobs = n_jobs if n_jobs > 0 else os.cpu_count()
        self.models_dir = get_client_paths(client_id)['models_dir']

    def train_cluster_models(self, X_train: pd.DataFrame, y_train: np.ndarray,
                            cluster_labels: np.ndarray,
                            X_val: pd.DataFrame = None, y_val: np.ndarray = None,
                            val_cluster_labels: np.ndarray = None):
        """
        Train separate models for each cluster (with optional parallel processing)

        Args:
            X_train: Training features
            y_train: Training labels
            cluster_labels: Cluster assignments for training data
            X_val: Validation features
            y_val: Validation labels
            val_cluster_labels: Cluster assignments for validation data

        Returns:
            Dictionary of trained classifiers
        """
        logger.info("Training cluster-specific classifiers with GPU acceleration...")

        self.cluster_ids = np.unique(cluster_labels)

        if self.use_multiprocessing and len(self.cluster_ids) > 1:
            logger.info(f"Using multiprocessing with {self.n_jobs} parallel jobs")
            self._train_parallel(X_train, y_train, cluster_labels,
                               X_val, y_val, val_cluster_labels)
        else:
            logger.info("Using sequential training")
            self._train_sequential(X_train, y_train, cluster_labels,
                                 X_val, y_val, val_cluster_labels)

        logger.info(f"\nTrained classifiers for {len(self.cluster_ids)} clusters")

        return self.classifiers

    def _train_sequential(self, X_train, y_train, cluster_labels,
                         X_val, y_val, val_cluster_labels):
        """Train clusters sequentially"""
        for cluster_id in self.cluster_ids:
            logger.info(f"\n{'='*50}")
            logger.info(f"Training models for Cluster {cluster_id}")
            logger.info(f"{'='*50}")

            # Filter data for this cluster
            cluster_mask_train = cluster_labels == cluster_id
            X_cluster_train = X_train[cluster_mask_train]
            y_cluster_train = y_train[cluster_mask_train]

            # Filter validation data
            X_cluster_val = None
            y_cluster_val = None
            if X_val is not None and val_cluster_labels is not None:
                cluster_mask_val = val_cluster_labels == cluster_id
                X_cluster_val = X_val[cluster_mask_val]
                y_cluster_val = y_val[cluster_mask_val]

            logger.info(f"Cluster {cluster_id} - Training samples: {len(X_cluster_train)}")

            # Train models for each type
            cluster_models = {}
            for model_type in CLASSIFICATION_CONFIG['models']:
                logger.info(f"\nTraining {model_type} for Cluster {cluster_id}...")

                classifier = DenialClassifier(
                    model_type=model_type,
                    cluster_id=cluster_id,
                    models_dir=self.models_dir
                )

                classifier.train(
                    X_cluster_train, y_cluster_train,
                    X_cluster_val, y_cluster_val
                )

                # Save model
                classifier.save_model()

                cluster_models[model_type] = classifier

            self.classifiers[cluster_id] = cluster_models

    def _train_parallel(self, X_train, y_train, cluster_labels,
                       X_val, y_val, val_cluster_labels):
        """Train clusters in parallel using multiprocessing"""
        import multiprocessing as mp

        # Prepare arguments for each cluster
        training_args = []
        for cluster_id in self.cluster_ids:
            # Filter data for this cluster
            cluster_mask_train = cluster_labels == cluster_id
            X_cluster_train = X_train[cluster_mask_train]
            y_cluster_train = y_train[cluster_mask_train]

            # Filter validation data
            X_cluster_val = None
            y_cluster_val = None
            if X_val is not None and val_cluster_labels is not None:
                cluster_mask_val = val_cluster_labels == cluster_id
                X_cluster_val = X_val[cluster_mask_val]
                y_cluster_val = y_val[cluster_mask_val]

            training_args.append((
                cluster_id,
                X_cluster_train,
                y_cluster_train,
                X_cluster_val,
                y_cluster_val,
                CLASSIFICATION_CONFIG['models'],
                self.models_dir
            ))

        # Train in parallel
        # Note: Using 'spawn' context to avoid issues with CUDA in forked processes
        ctx = mp.get_context('spawn')
        with ctx.Pool(processes=min(self.n_jobs, len(self.cluster_ids))) as pool:
            results = pool.map(_train_single_cluster, training_args)

        # Collect results
        for cluster_id, cluster_models in results:
            self.classifiers[cluster_id] = cluster_models

    def predict(self, X: pd.DataFrame, cluster_labels: np.ndarray,
               model_type: str = 'random_forest') -> np.ndarray:
        """
        Predict using cluster-specific models

        Args:
            X: Feature matrix
            cluster_labels: Cluster assignments
            model_type: Type of model to use for prediction

        Returns:
            Predictions
        """
        predictions = np.zeros(len(X), dtype=int)

        for cluster_id in self.cluster_ids:
            cluster_mask = cluster_labels == cluster_id

            if cluster_mask.sum() == 0:
                continue

            X_cluster = X[cluster_mask]

            classifier = self.classifiers[cluster_id][model_type]
            cluster_predictions = classifier.predict(X_cluster)

            predictions[cluster_mask] = cluster_predictions

        return predictions

    def evaluate_all_clusters(self, X_test: pd.DataFrame, y_test: np.ndarray,
                             cluster_labels: np.ndarray) -> Dict:
        """
        Evaluate all cluster-specific models

        Args:
            X_test: Test features
            y_test: Test labels
            cluster_labels: Cluster assignments

        Returns:
            Dictionary of evaluation metrics per cluster
        """
        results = {}

        for cluster_id in self.cluster_ids:
            cluster_mask = cluster_labels == cluster_id

            if cluster_mask.sum() == 0:
                continue

            X_cluster = X_test[cluster_mask]
            y_cluster = y_test[cluster_mask]

            cluster_results = {}
            for model_type, classifier in self.classifiers[cluster_id].items():
                metrics = classifier.evaluate(X_cluster, y_cluster)
                cluster_results[model_type] = metrics

            results[cluster_id] = cluster_results

        return results
