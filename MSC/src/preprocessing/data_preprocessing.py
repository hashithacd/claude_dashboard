"""
Data preprocessing module for healthcare claims
Handles data cleaning, transformation, and feature engineering
"""
import pandas as pd
import numpy as np
import logging
from sklearn.preprocessing import StandardScaler, LabelEncoder
from sklearn.model_selection import train_test_split
from datetime import datetime
import pickle
from pathlib import Path

from config.config import PREPROCESSING_CONFIG, PROCESSED_DATA_DIR, get_client_paths
from database.database import db_manager
from database.models import Claim

logger = logging.getLogger(__name__)


class DataPreprocessor:
    """Handles data preprocessing and feature engineering"""

    def __init__(self, client_id: str = 'default'):
        self.client_id = client_id
        self.config = PREPROCESSING_CONFIG
        self.scaler = StandardScaler()
        self.label_encoders = {}
        self.feature_stats = {}
        self._processed_dir = get_client_paths(client_id)['processed_dir']

    def load_data_from_database(self, limit=None):
        """
        Load claims data from database

        Args:
            limit: Optional limit on number of records

        Returns:
            pandas DataFrame
        """
        try:
            with db_manager.session_scope() as session:
                query = session.query(Claim).filter(Claim.client_id == self.client_id)

                if limit:
                    query = query.limit(limit)

                claims = query.all()

                # Convert to DataFrame
                data = []
                for claim in claims:
                    data.append({
                        'claim_id': claim.claim_id,
                        'subscriber_id': claim.subscriber_id,
                        'payer_id': claim.payer_id,
                        'carrier_name': claim.carrier_name,
                        'provider_id': claim.provider_id,
                        'procedure_code': claim.procedure_code,
                        'diagnosis_code': claim.diagnosis_code,
                        'place_of_service': claim.place_of_service,
                        'claim_amount': claim.claim_amount,
                        'allowed_amount': claim.allowed_amount,
                        'paid_amount': claim.paid_amount,
                        'service_date': claim.service_date,
                        'submission_date': claim.submission_date,
                        'processed_date': claim.processed_date,
                        'subscriber_gender': claim.subscriber_gender,
                        'subscriber_age': claim.subscriber_age,
                        'subscriber_state': claim.subscriber_state,
                        'service_duration': claim.service_duration,
                        'units': claim.units,
                        'days_to_process': claim.days_to_process,
                        'denial_status': claim.denial_status,
                        'denial_category': claim.denial_category,
                        'denial_reason': claim.denial_reason
                    })

                df = pd.DataFrame(data)
                logger.info(f"Loaded {len(df)} records from database")
                return df

        except Exception as e:
            logger.error(f"Error loading data from database: {e}")
            raise

    def clean_data(self, df):
        """
        Clean and validate data

        Args:
            df: Input DataFrame

        Returns:
            Cleaned DataFrame
        """
        logger.info("Starting data cleaning...")

        # Make a copy
        df_clean = df.copy()

        # Remove duplicates
        initial_count = len(df_clean)
        df_clean = df_clean.drop_duplicates(subset=['claim_id'])
        logger.info(f"Removed {initial_count - len(df_clean)} duplicate records")

        # Handle missing values in numerical columns
        numerical_cols = self.config['numerical_features']
        for col in numerical_cols:
            if col in df_clean.columns:
                # Fill missing values with median
                median_value = df_clean[col].median()
                df_clean[col].fillna(median_value, inplace=True)

        # Handle missing values in categorical columns
        categorical_cols = self.config['categorical_features']
        for col in categorical_cols:
            if col in df_clean.columns:
                # Fill missing values with 'UNKNOWN'
                df_clean[col].fillna('UNKNOWN', inplace=True)

        # Remove records with missing target
        target_col = self.config['target_column']
        if target_col in df_clean.columns:
            df_clean = df_clean[df_clean[target_col].notna()]
            df_clean = df_clean[df_clean[target_col] != '']

        logger.info(f"Data cleaning complete. Final records: {len(df_clean)}")
        return df_clean

    def engineer_features(self, df):
        """
        Create derived features

        Args:
            df: Input DataFrame

        Returns:
            DataFrame with engineered features
        """
        logger.info("Engineering features...")

        df_eng = df.copy()

        # Date-based features
        if 'service_date' in df_eng.columns and 'submission_date' in df_eng.columns:
            df_eng['service_date'] = pd.to_datetime(df_eng['service_date'])
            df_eng['submission_date'] = pd.to_datetime(df_eng['submission_date'])

            # Days between service and submission
            df_eng['days_to_submission'] = (
                df_eng['submission_date'] - df_eng['service_date']
            ).dt.days

            # Month and day of week for service date
            df_eng['service_month'] = df_eng['service_date'].dt.month
            df_eng['service_day_of_week'] = df_eng['service_date'].dt.dayofweek
            df_eng['service_quarter'] = df_eng['service_date'].dt.quarter

        # Amount-based features
        if 'claim_amount' in df_eng.columns and 'allowed_amount' in df_eng.columns:
            # Allowed amount ratio
            df_eng['allowed_ratio'] = np.where(
                df_eng['claim_amount'] > 0,
                df_eng['allowed_amount'] / df_eng['claim_amount'],
                0
            )

        if 'claim_amount' in df_eng.columns and 'paid_amount' in df_eng.columns:
            # Paid amount ratio
            df_eng['paid_ratio'] = np.where(
                df_eng['claim_amount'] > 0,
                df_eng['paid_amount'] / df_eng['claim_amount'],
                0
            )

            # Denied amount
            df_eng['denied_amount'] = df_eng['claim_amount'] - df_eng['paid_amount'].fillna(0)

        # Claim complexity indicator
        if 'units' in df_eng.columns and 'service_duration' in df_eng.columns:
            df_eng['claim_complexity'] = df_eng['units'] * df_eng['service_duration'].fillna(1)

        # Age group
        if 'subscriber_age' in df_eng.columns:
            df_eng['age_group'] = pd.cut(
                df_eng['subscriber_age'],
                bins=[0, 18, 35, 50, 65, 100],
                labels=['0-18', '19-35', '36-50', '51-65', '65+']
            )

        # Claim amount category
        if 'claim_amount' in df_eng.columns:
            df_eng['amount_category'] = pd.cut(
                df_eng['claim_amount'],
                bins=[0, 100, 500, 1000, 5000, float('inf')],
                labels=['very_low', 'low', 'medium', 'high', 'very_high']
            )

        logger.info("Feature engineering complete")
        return df_eng

    def encode_categorical_features(self, df, fit=True):
        """
        Encode categorical features using Label Encoding

        Args:
            df: Input DataFrame
            fit: Whether to fit encoders (True for training, False for inference)

        Returns:
            DataFrame with encoded features
        """
        logger.info("Encoding categorical features...")

        df_encoded = df.copy()
        categorical_cols = self.config['categorical_features']

        for col in categorical_cols:
            if col in df_encoded.columns:
                if fit:
                    # Fit and transform
                    le = LabelEncoder()
                    df_encoded[f'{col}_encoded'] = le.fit_transform(df_encoded[col].astype(str))
                    self.label_encoders[col] = le
                else:
                    # Transform only
                    if col in self.label_encoders:
                        le = self.label_encoders[col]
                        # Handle unseen labels (dictionary lookup; same codes as
                        # le.transform for known labels, -1 for unseen ones)
                        lookup = {c: i for i, c in enumerate(le.classes_)}
                        df_encoded[f'{col}_encoded'] = (
                            df_encoded[col].astype(str).map(lookup).fillna(-1).astype(int)
                        )
                    else:
                        logger.warning(f"No encoder found for {col}")

        logger.info("Categorical encoding complete")
        return df_encoded

    def normalize_numerical_features(self, df, fit=True):
        """
        Normalize numerical features using StandardScaler

        Args:
            df: Input DataFrame
            fit: Whether to fit scaler (True for training, False for inference)

        Returns:
            DataFrame with normalized features
        """
        logger.info("Normalizing numerical features...")

        df_normalized = df.copy()
        numerical_cols = self.config['numerical_features']

        # Get columns that exist in DataFrame
        cols_to_normalize = [col for col in numerical_cols if col in df_normalized.columns]

        if fit:
            # Fit and transform
            df_normalized[cols_to_normalize] = self.scaler.fit_transform(
                df_normalized[cols_to_normalize]
            )
            # Store feature statistics
            self.feature_stats['mean'] = self.scaler.mean_
            self.feature_stats['std'] = self.scaler.scale_
        else:
            # Transform only
            df_normalized[cols_to_normalize] = self.scaler.transform(
                df_normalized[cols_to_normalize]
            )

        logger.info("Normalization complete")
        return df_normalized

    def prepare_training_data(self, df):
        """
        Prepare data for model training

        Args:
            df: Input DataFrame

        Returns:
            Tuple of (X_train, X_val, X_test, y_train, y_val, y_test)
        """
        logger.info("Preparing training data...")

        # Get target column
        target_col = self.config['target_column']

        # Separate features and target
        feature_cols = [col for col in df.columns if col.endswith('_encoded') or
                       col in self.config['numerical_features'] or
                       col in ['days_to_submission', 'service_month', 'service_day_of_week',
                              'allowed_ratio', 'paid_ratio', 'denied_amount', 'claim_complexity']]

        feature_cols = [col for col in feature_cols if col in df.columns]

        X = df[feature_cols]
        y = df[target_col]

        # Encode target
        le_target = LabelEncoder()
        y_encoded = le_target.fit_transform(y)
        self.label_encoders['target'] = le_target

        # Split data
        test_size = self.config['test_size']
        val_size = self.config['validation_size']
        random_state = self.config['random_state']

        # First split: train+val vs test
        X_temp, X_test, y_temp, y_test = train_test_split(
            X, y_encoded, test_size=test_size, random_state=random_state, stratify=y_encoded
        )

        # Second split: train vs val
        val_size_adjusted = val_size / (1 - test_size)
        X_train, X_val, y_train, y_val = train_test_split(
            X_temp, y_temp, test_size=val_size_adjusted, random_state=random_state, stratify=y_temp
        )

        logger.info(f"Training set: {len(X_train)}, Validation set: {len(X_val)}, Test set: {len(X_test)}")

        return X_train, X_val, X_test, y_train, y_val, y_test

    def save_preprocessor(self, filepath=None):
        """
        Save preprocessor state (scalers, encoders, etc.)

        Args:
            filepath: Path to save preprocessor
        """
        if filepath is None:
            filepath = self._processed_dir / 'preprocessor.pkl'

        preprocessor_state = {
            'scaler': self.scaler,
            'label_encoders': self.label_encoders,
            'feature_stats': self.feature_stats,
            'config': self.config
        }

        with open(filepath, 'wb') as f:
            pickle.dump(preprocessor_state, f)

        logger.info(f"Preprocessor saved to {filepath}")

    def load_preprocessor(self, filepath=None):
        """
        Load preprocessor state

        Args:
            filepath: Path to load preprocessor from
        """
        if filepath is None:
            filepath = self._processed_dir / 'preprocessor.pkl'

        with open(filepath, 'rb') as f:
            preprocessor_state = pickle.load(f)

        self.scaler = preprocessor_state['scaler']
        self.label_encoders = preprocessor_state['label_encoders']
        self.feature_stats = preprocessor_state['feature_stats']
        self.config = preprocessor_state['config']

        logger.info(f"Preprocessor loaded from {filepath}")

    def preprocess_pipeline(self, df=None, fit=True):
        """
        Full preprocessing pipeline

        Args:
            df: Input DataFrame (if None, load from database)
            fit: Whether to fit preprocessor (True for training, False for inference)

        Returns:
            Processed DataFrame
        """
        # Load data if not provided
        if df is None:
            df = self.load_data_from_database()

        # Clean data
        df = self.clean_data(df)

        # Engineer features
        df = self.engineer_features(df)

        # Encode categorical features
        df = self.encode_categorical_features(df, fit=fit)

        # Normalize numerical features
        df = self.normalize_numerical_features(df, fit=fit)

        # Save preprocessor if fitting
        if fit:
            self.save_preprocessor()

        return df
