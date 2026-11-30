"""
Configuration settings for the Healthcare Claims Denial Prediction System
"""
import os
from pathlib import Path

# Base directories
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / 'data'
RAW_DATA_DIR = DATA_DIR / 'raw'
PROCESSED_DATA_DIR = DATA_DIR / 'processed'
MODELS_DIR = DATA_DIR / 'models'
LOGS_DIR = BASE_DIR / 'logs'

# Database Configuration (Local SQLite)
DATABASE_CONFIG = {
    'type': 'sqlite',
    'database': str(DATA_DIR / 'claims_database.db'),
    'echo': False
}

# Alternative PostgreSQL configuration (commented out)
# DATABASE_CONFIG = {
#     'type': 'postgresql',
#     'host': 'localhost',
#     'port': 5432,
#     'database': 'healthcare_claims',
#     'username': 'your_username',
#     'password': 'your_password'
# }

# Data Preprocessing Configuration
PREPROCESSING_CONFIG = {
    'test_size': 0.2,
    'validation_size': 0.1,
    'random_state': 42,
    'categorical_features': [
        'subscriber_id',
        'payer_id',
        'carrier_name',
        'provider_id',
        'procedure_code',
        'diagnosis_code',
        'place_of_service',
        'subscriber_gender',
        'subscriber_state'
    ],
    'numerical_features': [
        'claim_amount',
        'allowed_amount',
        'subscriber_age',
        'service_duration',
        'units',
        'days_to_process'
    ],
    'target_column': 'denial_category',
    'date_features': ['service_date', 'submission_date', 'processed_date']
}

# Embedding Network Configuration
EMBEDDING_CONFIG = {
    'embedding_dim': 50,
    'min_frequency': 5,
    'max_vocab_size': 10000,
    'learning_rate': 0.001,
    'batch_size': 256,
    'epochs': 50,
    'early_stopping_patience': 5,
    'validation_split': 0.2
}

# Clustering Configuration
CLUSTERING_CONFIG = {
    'algorithm': 'kmeans',  # 'kmeans', 'hierarchical', 'dbscan'
    'n_clusters': 5,
    'max_clusters': 10,
    'random_state': 42,
    'silhouette_threshold': 0.5,
    'features_for_clustering': ['total_claims', 'avg_claim_amount', 'denial_rate']
}

# Classification Model Configuration
CLASSIFICATION_CONFIG = {
    'models': ['random_forest', 'gradient_boosting', 'neural_network'],
    'cv_folds': 5,
    'random_state': 42,

    # Random Forest
    'rf_params': {
        'n_estimators': 100,
        'max_depth': 20,
        'min_samples_split': 10,
        'min_samples_leaf': 5,
        'random_state': 42,
        'n_jobs': -1
    },

    # Gradient Boosting
    'gb_params': {
        'n_estimators': 100,
        'learning_rate': 0.1,
        'max_depth': 10,
        'min_samples_split': 10,
        'min_samples_leaf': 5,
        'random_state': 42
    },

    # Neural Network
    'nn_params': {
        'hidden_layers': [128, 64, 32],
        'activation': 'relu',
        'dropout_rate': 0.3,
        'learning_rate': 0.001,
        'batch_size': 128,
        'epochs': 100,
        'early_stopping_patience': 10
    }
}

# Ensemble Configuration
ENSEMBLE_CONFIG = {
    'method': 'stacking',  # 'voting', 'stacking', 'weighted'
    'voting_type': 'soft',  # 'hard', 'soft'
    'weights': None,  # Auto-calculate based on validation performance
    'meta_learner': 'logistic_regression'  # For stacking
}

# Prediction Configuration
PREDICTION_CONFIG = {
    'confidence_threshold': 0.7,
    'enable_anomaly_detection': True,
    'anomaly_threshold': 0.05
}

# Logging Configuration
LOGGING_CONFIG = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'standard': {
            'format': '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        },
    },
    'handlers': {
        'file': {
            'class': 'logging.FileHandler',
            'filename': str(LOGS_DIR / 'application.log'),
            'formatter': 'standard',
            'level': 'INFO',
        },
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'standard',
            'level': 'INFO',
        },
    },
    'root': {
        'handlers': ['file', 'console'],
        'level': 'INFO',
    },
}

GLOBAL_MODELS_DIR = MODELS_DIR / 'global'

# Supervised Contrastive Learning Configuration
CONTRASTIVE_CONFIG = {
    'temperature': 0.07,        # τ in SupConLoss — lower = sharper contrast
    'projection_dim': 128,      # Projection head output dim (before contrastive loss)
    'pretrain_epochs': 30,      # SupCon pretraining epochs
    'finetune_epochs': 20,      # CrossEntropy fine-tuning epochs after pretraining
    'learning_rate': 0.001,
    'batch_size': 256,
    'early_stopping_patience': 5,
}

# Clinical NLP — Text Embedding of denial_reason
TEXT_EMBEDDING_CONFIG = {
    'enabled': False,                              # Toggle (requires transformers)
    'model_name': 'emilyalsentzer/Bio_ClinicalBERT',
    'output_dim': 64,                              # Final projected dimension
    'max_length': 128,                             # Max tokens per denial reason
    'batch_size': 32,
    'fallback': 'tfidf',                           # Used when transformers unavailable
    'tfidf_max_features': 1000,
    'tfidf_svd_components': 64,
    'text_column': 'denial_reason',
}

# Conformal Prediction Configuration
CONFORMAL_CONFIG = {
    'enabled': True,            # Toggle on/off in prediction pipeline
    'significance': 0.1,        # α — coverage guarantee = 1-α (default: 90%)
    'calibration_split': 0.15,  # Fraction of validation set used for calibration
}

# Soft Mixture of Experts Configuration
MOE_CONFIG = {
    'n_experts': 5,
    'gate_hidden_dim': 64,       # Hidden dim of gating MLP
    'gate_init_epochs': 20,      # Gate pre-training epochs on K-means assignments
    'joint_iterations': 15,      # EM alternating optimization iterations
    'expert_n_estimators': 100,  # XGBoost estimators per expert
    'expert_max_depth': 10,
    'random_state': 42,
    'min_expert_weight': 0.05,   # Minimum gate weight to include sample in expert training
}

# Federated Learning Configuration
FEDERATION_CONFIG = {
    # Round settings
    'n_rounds': 10,             # Number of global aggregation rounds
    'local_epochs': 5,          # Local training epochs per round per client
    'client_fraction': 1.0,     # Fraction of clients selected per round (1.0 = all)

    # FedProx proximal term
    'fedprox_mu': 0.01,         # μ=0 → standard FedAvg; μ>0 → FedProx regularisation

    # Differential Privacy
    'dp_enabled': False,        # Toggle DP on/off
    'dp_epsilon': 1.0,          # Privacy budget ε (smaller = stronger privacy)
    'dp_delta': 1e-5,           # Failure probability δ (typically 1e-5)
    'dp_max_grad_norm': 1.0,    # L2 clipping bound (sensitivity S)

    # Paths
    'global_model_dir': str(MODELS_DIR / 'global'),
}

# Create base directories if they don't exist
for directory in [RAW_DATA_DIR, PROCESSED_DATA_DIR, MODELS_DIR, LOGS_DIR]:
    directory.mkdir(parents=True, exist_ok=True)


def get_client_paths(client_id: str) -> dict:
    """
    Return client-specific directory paths, creating them on first use.

    Args:
        client_id: Unique client identifier string

    Returns:
        Dict with 'models_dir' and 'processed_dir' as Path objects
    """
    client_models = MODELS_DIR / client_id
    client_processed = PROCESSED_DATA_DIR / client_id
    client_models.mkdir(parents=True, exist_ok=True)
    client_processed.mkdir(parents=True, exist_ok=True)
    return {
        'models_dir': client_models,
        'processed_dir': client_processed,
    }
