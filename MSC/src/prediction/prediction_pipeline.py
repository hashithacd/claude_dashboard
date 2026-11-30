"""
Prediction pipeline for new claims
Implements the complete inference workflow from the architecture diagram
"""
import numpy as np
import pandas as pd
import logging
from pathlib import Path
from typing import Dict, List, Tuple
from datetime import datetime

from preprocessing.data_preprocessing import DataPreprocessor
from embedding.embedding_network import EmbeddingPipeline
from models.clustering.carrier_clustering import CarrierClusterer
from config.config import PREPROCESSING_CONFIG
from models.classification.ensemble_model import ClusterEnsembleManager
from config.config import PREDICTION_CONFIG, MODELS_DIR, PROCESSED_DATA_DIR, get_client_paths
from database.database import db_manager
from database.models import Claim, ClaimPrediction

logger = logging.getLogger(__name__)


class AnomalyDetector:
    """Detects anomalies in claim data"""

    def __init__(self, threshold=0.05):
        self.threshold = threshold
        self.feature_stats = {}

    def fit(self, X: np.ndarray, feature_names: List[str] = None):
        """
        Fit anomaly detector on training data

        Args:
            X: Training features
            feature_names: Names of features
        """
        # Convert to numpy array and handle NaN/inf values
        X = np.asarray(X, dtype=np.float64)

        # Replace inf with NaN
        X = np.where(np.isinf(X), np.nan, X)

        # Compute statistics, using nanmean, nanstd, etc. to handle NaN values
        self.feature_stats = {
            'mean': np.nanmean(X, axis=0),
            'std': np.nanstd(X, axis=0),
            'min': np.nanmin(X, axis=0),
            'max': np.nanmax(X, axis=0)
        }

        # Replace NaN in std with 1.0 to avoid division by zero
        self.feature_stats['std'] = np.where(
            np.isnan(self.feature_stats['std']) | (self.feature_stats['std'] == 0),
            1.0,
            self.feature_stats['std']
        )

        if feature_names:
            self.feature_names = feature_names

        logger.info("Anomaly detector fitted")

    def detect(self, X: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """
        Detect anomalies in new data

        Args:
            X: Feature matrix

        Returns:
            Tuple of (is_anomaly array, anomaly_scores)
        """
        # Convert to numpy array and handle NaN/inf values
        X = np.asarray(X, dtype=np.float64)
        X = np.where(np.isinf(X), np.nan, X)

        # Check if feature dimensions match
        expected_n_features = len(self.feature_stats['mean'])
        actual_n_features = X.shape[1] if len(X.shape) > 1 else 1

        if actual_n_features != expected_n_features:
            logger.warning(f"Feature dimension mismatch in anomaly detection. "
                          f"Expected {expected_n_features} features, got {actual_n_features}. "
                          f"Skipping anomaly detection.")
            # Return no anomalies detected
            n_samples = X.shape[0] if len(X.shape) > 1 else 1
            return np.zeros(n_samples, dtype=bool), np.zeros(n_samples)

        # Calculate z-scores, handling NaN values
        z_scores = np.abs((X - self.feature_stats['mean']) / (self.feature_stats['std'] + 1e-8))

        # Replace NaN z-scores with 0
        z_scores = np.where(np.isnan(z_scores), 0, z_scores)

        # Anomaly score is max z-score across features
        anomaly_scores = np.nanmax(z_scores, axis=1)

        # Mark as anomaly if score exceeds threshold
        is_anomaly = anomaly_scores > (1.0 / self.threshold)

        return is_anomaly, anomaly_scores

    def save(self, filepath: Path = None):
        """Save anomaly detector"""
        if filepath is None:
            filepath = MODELS_DIR / 'anomaly_detector.pkl'

        import pickle
        with open(filepath, 'wb') as f:
            pickle.dump(self.feature_stats, f)

        logger.info(f"Anomaly detector saved to {filepath}")

    def load(self, filepath: Path = None):
        """Load anomaly detector"""
        if filepath is None:
            filepath = MODELS_DIR / 'anomaly_detector.pkl'

        import pickle
        with open(filepath, 'rb') as f:
            self.feature_stats = pickle.load(f)

        logger.info(f"Anomaly detector loaded from {filepath}")


class PredictionPipeline:
    """Complete prediction pipeline for new claims"""

    def __init__(self, client_id: str = 'default'):
        self.client_id = client_id
        self.preprocessor = None
        self.embedding_pipeline = None
        self.clusterer = None
        self.ensemble_manager = None
        self.anomaly_detector = None
        self.label_encoders = {}
        self.is_fitted = False
        self.category_mapping = None
        paths = get_client_paths(client_id)
        self._models_dir = paths['models_dir']

    def _build_category_mapping(self):
        """Build mapping from numeric IDs to category names from database"""
        try:
            from database.database import db_manager
            from database.models import Claim

            with db_manager.session_scope() as session:
                # Get unique denial categories from database
                categories = session.query(Claim.denial_category).filter(
                    Claim.client_id == self.client_id
                ).distinct().all()
                categories = sorted([c[0] for c in categories if c[0] is not None])

                # LabelEncoder encodes in alphabetical order
                self.category_mapping = {i: cat for i, cat in enumerate(categories)}

                logger.info(f"Built category mapping with {len(self.category_mapping)} categories")
                logger.info(f"Sample mapping: {dict(list(self.category_mapping.items())[:3])}")

        except Exception as e:
            logger.warning(f"Could not build category mapping from database: {e}")
            # Fallback - will use whatever the model returns
            self.category_mapping = None

    def load_models(self):
        """Load all trained models"""
        logger.info("Loading trained models...")

        try:
            # Load preprocessor (client-specific)
            self.preprocessor = DataPreprocessor(client_id=self.client_id)
            self.preprocessor.load_preprocessor()
            self.label_encoders = self.preprocessor.label_encoders

            # Load clusterer (client-specific)
            self.clusterer = CarrierClusterer(client_id=self.client_id)
            self.clusterer.load_model()

            # Load ensemble manager (client-specific)
            self.ensemble_manager = ClusterEnsembleManager(client_id=self.client_id)

            # Load cluster-specific ensembles from client's model directory
            for cluster_id in range(self.clusterer.n_clusters):
                try:
                    from models.classification.ensemble_model import EnsembleModel
                    ensemble = EnsembleModel({}, method='voting')  # Placeholder
                    ensemble.load_model(self._models_dir / f'ensemble_cluster_{cluster_id}.pkl')
                    self.ensemble_manager.cluster_ensembles[cluster_id] = ensemble
                except FileNotFoundError:
                    logger.warning(f"Ensemble model for cluster {cluster_id} not found")

            # Load anomaly detector if enabled
            if PREDICTION_CONFIG['enable_anomaly_detection']:
                self.anomaly_detector = AnomalyDetector(
                    threshold=PREDICTION_CONFIG['anomaly_threshold']
                )
                try:
                    self.anomaly_detector.load(self._models_dir / 'anomaly_detector.pkl')
                except FileNotFoundError:
                    logger.warning("Anomaly detector not found. Anomaly detection disabled.")
                    self.anomaly_detector = None

            # Load embedding pipeline (client-specific vocabularies + trained network)
            self.embedding_pipeline = EmbeddingPipeline(
                categorical_features=PREPROCESSING_CONFIG['categorical_features'],
                client_id=self.client_id
            )
            try:
                self.embedding_pipeline.load()
            except FileNotFoundError:
                logger.warning("Embedding pipeline not found — falling back to label-encoded features")
                self.embedding_pipeline = None

            # Build category mapping from database
            self._build_category_mapping()

            self.is_fitted = True
            logger.info("All models loaded successfully")

        except Exception as e:
            logger.error(f"Error loading models: {e}")
            raise

    def preprocess_new_data(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Preprocess new incoming data

        Args:
            df: DataFrame with new claims

        Returns:
            Preprocessed DataFrame
        """
        logger.info(f"Preprocessing {len(df)} new claims...")

        # Clean data
        df = self.preprocessor.clean_data(df)

        # Engineer features
        df = self.preprocessor.engineer_features(df)

        # Encode categorical features (fit=False for inference)
        df = self.preprocessor.encode_categorical_features(df, fit=False)

        # Normalize numerical features (fit=False for inference)
        df = self.preprocessor.normalize_numerical_features(df, fit=False)

        logger.info("Preprocessing complete")

        return df

    def detect_new_features(self, df: pd.DataFrame) -> List[str]:
        """
        Detect features in new data that weren't seen during training

        Args:
            df: Preprocessed DataFrame

        Returns:
            List of new/unseen features
        """
        new_features = []

        for col in self.preprocessor.config['categorical_features']:
            if col in df.columns:
                encoded_col = f'{col}_encoded'
                if encoded_col in df.columns:
                    # Check for -1 values (unseen categories)
                    unseen_mask = df[encoded_col] == -1
                    if unseen_mask.any():
                        new_features.append(col)
                        logger.warning(f"Unseen values in feature '{col}': {unseen_mask.sum()} records")

        return new_features

    def assign_clusters(self, df: pd.DataFrame) -> np.ndarray:
        """
        Assign claims to carrier clusters

        Args:
            df: Preprocessed DataFrame

        Returns:
            Cluster assignments
        """
        logger.info("Assigning claims to clusters...")

        # Prepare carrier features (simplified for prediction)
        carrier_features = df.groupby(['carrier_name', 'payer_id']).agg({
            'claim_amount': ['count', 'mean']
        }).reset_index()

        carrier_features.columns = ['carrier_name', 'payer_id', 'total_claims', 'avg_claim_amount']

        # Assign denial rate based on historical data (or use default)
        carrier_features['denial_rate'] = 0.1  # Default value

        # Predict clusters
        cluster_labels = self.clusterer.predict(carrier_features)

        # Map back to original dataframe
        carrier_cluster_map = dict(zip(
            carrier_features.apply(lambda x: (x['carrier_name'], x['payer_id']), axis=1),
            cluster_labels
        ))

        df_clusters = df.apply(
            lambda x: carrier_cluster_map.get((x['carrier_name'], x['payer_id']), 0),
            axis=1
        ).values

        logger.info(f"Cluster distribution: {np.bincount(df_clusters)}")

        return df_clusters

    def predict(self, df: pd.DataFrame, return_proba: bool = False) -> pd.DataFrame:
        """
        Make predictions for new claims

        Args:
            df: DataFrame with new claims
            return_proba: Whether to return probability scores

        Returns:
            DataFrame with predictions
        """
        if not self.is_fitted:
            raise RuntimeError("Models not loaded. Call load_models() first.")

        logger.info(f"Making predictions for {len(df)} claims...")

        # Store original claim IDs
        claim_ids = df['claim_id'].values if 'claim_id' in df.columns else None

        # Preprocess data
        df_processed = self.preprocess_new_data(df)

        # Check for new/unseen features
        new_features = self.detect_new_features(df_processed)
        if new_features:
            logger.warning(f"Found unseen features: {new_features}")

        # Assign clusters
        cluster_labels = self.assign_clusters(df_processed)

        # Prepare features for prediction using embedding vectors + numerical features
        engineered_numerical_features = [
            'days_to_submission', 'service_month', 'service_day_of_week', 'service_quarter',
            'allowed_ratio', 'paid_ratio', 'denied_amount'
        ]

        numerical_cols = [col for col in df_processed.columns
                         if col in self.preprocessor.config['numerical_features']
                         or col in engineered_numerical_features]

        if self.embedding_pipeline is not None:
            # Replace label-encoded columns with learned embedding vectors
            embeddings = self.embedding_pipeline.transform(df_processed)
            X = np.hstack([embeddings, df_processed[numerical_cols].values])
            logger.info(
                f"Features: {embeddings.shape[1]} embedding dims + "
                f"{len(numerical_cols)} numerical = {X.shape[1]} total"
            )
        else:
            # Fallback: label-encoded integers + numerical features
            feature_cols = [col for col in df_processed.columns
                           if col.endswith('_encoded') or col in numerical_cols]
            X = df_processed[feature_cols].values
            logger.info(f"Features (fallback): {len(feature_cols)} label-encoded + numerical")

        # Detect anomalies
        is_anomaly = np.zeros(len(X), dtype=bool)
        anomaly_scores = np.zeros(len(X))

        if self.anomaly_detector:
            is_anomaly, anomaly_scores = self.anomaly_detector.detect(X)
            logger.info(f"Detected {is_anomaly.sum()} anomalies")

        # Make predictions using ensemble models
        if return_proba:
            predictions_proba = self.ensemble_manager.predict_proba(X, cluster_labels)
            # Get indices of max probability
            prediction_indices = np.argmax(predictions_proba, axis=1)
            # Map indices to actual class values using global_classes_
            predicted_ids = self.ensemble_manager.global_classes_[prediction_indices]
        else:
            predicted_ids = self.ensemble_manager.predict(X, cluster_labels)
            predictions_proba = None

        # Decode numeric IDs to category names using the mapping
        if self.category_mapping is not None:
            predicted_categories = np.array([
                self.category_mapping.get(int(pred_id), f"UNKNOWN_{pred_id}")
                for pred_id in predicted_ids
            ])
        else:
            # Fallback if mapping not available
            predicted_categories = predicted_ids

        logger.info(f"Sample predictions: {predicted_categories[:5]}")

        # Calculate confidence scores
        confidence_scores = np.ones(len(predicted_categories))
        if predictions_proba is not None:
            confidence_scores = np.max(predictions_proba, axis=1)

        # Create results DataFrame
        results = pd.DataFrame({
            'predicted_category': predicted_categories,
            'confidence_score': confidence_scores,
            'cluster_id': cluster_labels,
            'is_anomaly': is_anomaly,
            'anomaly_score': anomaly_scores
        })

        if claim_ids is not None:
            results.insert(0, 'claim_id', claim_ids)

        # Add probability columns if requested
        if predictions_proba is not None and self.ensemble_manager.global_classes_ is not None:
            # Map global_classes_ (numeric IDs) to category names
            for idx, class_id in enumerate(self.ensemble_manager.global_classes_):
                if self.category_mapping is not None:
                    class_name = self.category_mapping.get(int(class_id), f"CLASS_{class_id}")
                else:
                    class_name = str(class_id)
                results[f'prob_{class_name}'] = predictions_proba[:, idx]

        logger.info("Predictions complete")

        return results

    def predict_single_claim(self, claim_data: Dict) -> Dict:
        """
        Predict for a single claim

        Args:
            claim_data: Dictionary with claim attributes

        Returns:
            Dictionary with prediction results
        """
        # Convert to DataFrame
        df = pd.DataFrame([claim_data])

        # Make prediction
        results = self.predict(df, return_proba=True)

        # Convert to dictionary
        result_dict = results.iloc[0].to_dict()

        return result_dict

    def save_predictions_to_database(self, results: pd.DataFrame, model_version: str = '1.0'):
        """
        Save predictions to database

        Args:
            results: DataFrame with predictions
            model_version: Version of the model used
        """
        logger.info("Saving predictions to database...")

        try:
            with db_manager.session_scope() as session:
                for idx, row in results.iterrows():
                    # Get probability columns
                    prob_cols = [col for col in results.columns if col.startswith('prob_')]
                    probabilities = {col.replace('prob_', ''): float(row[col])
                                   for col in prob_cols}

                    prediction = ClaimPrediction(
                        client_id=self.client_id,
                        claim_id=row.get('claim_id'),
                        predicted_category=row['predicted_category'],
                        confidence_score=float(row['confidence_score']),
                        model_version=model_version,
                        cluster_id=int(row['cluster_id']),
                        prediction_probabilities=str(probabilities),
                        is_anomaly=bool(row['is_anomaly']),
                        anomaly_score=float(row['anomaly_score'])
                    )

                    session.add(prediction)

                logger.info(f"Saved {len(results)} predictions to database")

        except Exception as e:
            logger.error(f"Error saving predictions: {e}")
            raise

    def batch_predict(self, df: pd.DataFrame, batch_size: int = 1000) -> pd.DataFrame:
        """
        Predict in batches for large datasets

        Args:
            df: DataFrame with claims
            batch_size: Size of each batch

        Returns:
            DataFrame with all predictions
        """
        logger.info(f"Batch prediction for {len(df)} claims with batch size {batch_size}")

        all_results = []

        for i in range(0, len(df), batch_size):
            batch_df = df.iloc[i:i+batch_size]
            batch_results = self.predict(batch_df, return_proba=True)
            all_results.append(batch_results)

            logger.info(f"Processed batch {i//batch_size + 1}/{(len(df)-1)//batch_size + 1}")

        # Combine all results
        final_results = pd.concat(all_results, ignore_index=True)

        return final_results
