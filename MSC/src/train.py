"""
Training script for the Healthcare Claims Denial Prediction System
Implements the complete training pipeline
"""
import sys
import argparse
import logging
from pathlib import Path
import pandas as pd
import numpy as np

# Add src to path
sys.path.insert(0, str(Path(__file__).parent))

from utils.logger import setup_logging
from database import init_database, load_initial_data
from preprocessing import DataPreprocessor, PreprocessingDocumentation
from embedding import EmbeddingPipeline
from models.clustering import perform_carrier_clustering
from models.classification import ClusterSpecificClassifierTrainer, ClusterEnsembleManager
from prediction import AnomalyDetector
from config import PREPROCESSING_CONFIG, EMBEDDING_CONFIG
from config.config import (
    get_client_paths, FEDERATION_CONFIG,
    CONTRASTIVE_CONFIG, TEXT_EMBEDDING_CONFIG,
    CONFORMAL_CONFIG, MOE_CONFIG,
)

logger = logging.getLogger(__name__)


def train_complete_pipeline(data_file: str = None, skip_data_load: bool = False,
                          use_multiprocessing: bool = False, n_jobs: int = -1,
                          client_id: str = 'default', skip_embedding: bool = False,
                          use_contrastive: bool = False, use_text_embeddings: bool = False,
                          use_moe: bool = False):
    """
    Train the complete denial prediction pipeline with GPU acceleration.

    Args:
        data_file:          Path to data file (optional)
        skip_data_load:     Skip loading data from file if already in database
        use_multiprocessing: Use multiprocessing for parallel cluster training
        n_jobs:             Number of parallel jobs for multiprocessing
        client_id:          Client identifier for model and data isolation
        skip_embedding:      If True, load the existing embedding model instead of
                             training from scratch (post-federation).
        use_contrastive:     If True, use SupCon contrastive pretraining instead of
                             standard cross-entropy embedding training.
        use_text_embeddings: If True, encode the denial_reason text column via
                             ClinicalBERT and append to the feature matrix.
        use_moe:             If True, train a Soft Mixture of Experts instead of
                             the standard K-means + separate cluster classifiers.
    """
    logger.info("=" * 80)
    logger.info("HEALTHCARE CLAIMS DENIAL PREDICTION - TRAINING PIPELINE (GPU ACCELERATED)")
    logger.info(f"CLIENT: {client_id}")
    logger.info("=" * 80)

    client_paths = get_client_paths(client_id)

    # Results store: everything below is saved to the local DB + parquet so the
    # dashboard can report without re-running the models.
    import time
    from utils import results_store as rs
    _t_start = _t_lap = time.time()
    run_id = None

    def _store(fn, *a, **k):
        try:
            return fn(*a, **k)
        except Exception as exc:  # reporting must never break training
            logger.warning(f"results_store.{getattr(fn, '__name__', fn)} failed: {exc}")

    def _lap(label):
        nonlocal _t_lap
        now = time.time()
        if run_id:
            _store(rs.log_timing, run_id, label, now - _t_lap)
        _t_lap = now

    run_id = _store(rs.new_run, 'train', client_id, config={
        'skip_embedding': skip_embedding, 'contrastive': use_contrastive,
        'text_embeddings': use_text_embeddings, 'moe': use_moe})

    # Step 1: Initialize Database
    logger.info("\nStep 1: Initializing database...")
    init_database()

    # Step 2: Load Data
    if not skip_data_load:
        logger.info("\nStep 2: Loading data into database...")
        if data_file:
            load_initial_data(data_file, client_id=client_id)
        else:
            load_initial_data(client_id=client_id)
    else:
        logger.info("\nStep 2: Skipping data load (using existing database)")

    # Step 3: Preprocess Data
    logger.info("\nStep 3: Preprocessing data...")
    preprocessor = DataPreprocessor(client_id=client_id)
    documentation = PreprocessingDocumentation()

    # Load data from database
    df = preprocessor.load_data_from_database()
    documentation.document_data_quality(df, stage='raw')

    # Preprocess
    df_processed = preprocessor.preprocess_pipeline(df, fit=True)
    documentation.document_data_quality(df_processed, stage='processed')

    # Prepare training data
    X_train, X_val, X_test, y_train, y_val, y_test = preprocessor.prepare_training_data(df_processed)

    logger.info(f"Training set: {len(X_train)} samples")
    logger.info(f"Validation set: {len(X_val)} samples")
    logger.info(f"Test set: {len(X_test)} samples")

    # Document target distribution
    documentation.document_target_distribution(y_train, 'denial_category')

    # Save documentation
    documentation.save_documentation()
    documentation.save_report()

    # Step 3.5: Embedding Network — train from scratch OR load global trunk
    embedding_pipeline = EmbeddingPipeline(
        categorical_features=PREPROCESSING_CONFIG['categorical_features'],
        embedding_dim=EMBEDDING_CONFIG['embedding_dim'],
        client_id=client_id
    )

    if skip_embedding:
        logger.info(
            "\nStep 3.5: Loading existing embedding model "
            "(post-federation — preserving global trunk)..."
        )
        embedding_pipeline.load()
    elif use_contrastive:
        from embedding.contrastive import ContrastiveEmbeddingPipeline
        logger.info(
            "\nStep 3.5: Supervised contrastive pretraining (SupConLoss)..."
        )
        embedding_pipeline = ContrastiveEmbeddingPipeline(
            categorical_features=PREPROCESSING_CONFIG['categorical_features'],
            embedding_dim=EMBEDDING_CONFIG['embedding_dim'],
            client_id=client_id,
        )
        embedding_pipeline.fit(df_processed.loc[X_train.index], y_train)
    else:
        logger.info(
            "\nStep 3.5: Training embedding network for categorical feature representation..."
        )
        embedding_pipeline.fit(df_processed.loc[X_train.index], y_train)

    # Extract 64-dim embedding vectors for each split
    train_embeddings = embedding_pipeline.transform(df_processed.loc[X_train.index])
    val_embeddings = embedding_pipeline.transform(df_processed.loc[X_val.index])
    test_embeddings = embedding_pipeline.transform(df_processed.loc[X_test.index])

    logger.info(f"Embedding vectors: {train_embeddings.shape[1]} dimensions per sample")

    # Build augmented feature matrices: embedding vectors + numerical features
    numerical_cols = [col for col in X_train.columns if not col.endswith('_encoded')]
    X_train_aug = np.hstack([train_embeddings, X_train[numerical_cols].values])
    X_val_aug = np.hstack([val_embeddings, X_val[numerical_cols].values])
    X_test_aug = np.hstack([test_embeddings, X_test[numerical_cols].values])

    logger.info(
        f"Augmented features: {train_embeddings.shape[1]} embedding + "
        f"{len(numerical_cols)} numerical = {X_train_aug.shape[1]} total"
    )

    # Step 3.6: Clinical NLP — append denial_reason text embeddings (optional)
    if use_text_embeddings and 'denial_reason' in df_processed.columns:
        from embedding.text_embedding import DenialReasonEncoder
        logger.info("\nStep 3.6: Encoding denial_reason text (ClinicalBERT / TF-IDF)...")

        text_encoder = DenialReasonEncoder()
        text_encoder.fit(df_processed.loc[X_train.index]['denial_reason'])
        text_encoder.save(client_paths['processed_dir'] / 'text_encoder.pkl')

        train_text = text_encoder.transform(df_processed.loc[X_train.index]['denial_reason'])
        val_text   = text_encoder.transform(df_processed.loc[X_val.index]['denial_reason'])
        test_text  = text_encoder.transform(df_processed.loc[X_test.index]['denial_reason'])

        X_train_aug = np.hstack([X_train_aug, train_text])
        X_val_aug   = np.hstack([X_val_aug,   val_text])
        X_test_aug  = np.hstack([X_test_aug,  test_text])

        logger.info(
            f"Text embeddings appended: {train_text.shape[1]} dims → "
            f"total features now {X_train_aug.shape[1]}"
        )
    elif use_text_embeddings:
        logger.warning("denial_reason column not found — skipping text embeddings")

    _lap("1-3 data load, preprocessing, embedding")
    # Step 4: Carrier Clustering
    logger.info("\nStep 4: Performing carrier clustering...")
    cluster_labels, carrier_features = perform_carrier_clustering(df, client_id=client_id)

    # Map clusters to training data
    # Create a mapping from (carrier_name, payer_id) to cluster_id
    cluster_map = {}
    for idx, row in carrier_features.iterrows():
        key = (row['carrier_name'], row['payer_id'])
        cluster_map[key] = cluster_labels[idx]

    # Assign clusters to training/val/test data
    def assign_cluster(row_index):
        carrier_name = df_processed.iloc[row_index]['carrier_name']
        payer_id = df_processed.iloc[row_index]['payer_id']
        return cluster_map.get((carrier_name, payer_id), 0)

    train_clusters = X_train.index.map(assign_cluster).values
    val_clusters = X_val.index.map(assign_cluster).values
    test_clusters = X_test.index.map(assign_cluster).values

    logger.info(f"Cluster distribution in training: {dict(zip(*np.unique(train_clusters, return_counts=True)))}")

    _lap("4 carrier clustering")
    # Step 5: Train Cluster-Specific Classifiers
    logger.info("\nStep 5: Training cluster-specific classifiers with GPU acceleration...")
    trainer = ClusterSpecificClassifierTrainer(
        use_multiprocessing=use_multiprocessing,
        n_jobs=n_jobs,
        client_id=client_id
    )

    classifiers = trainer.train_cluster_models(
        X_train_aug, y_train, train_clusters,
        X_val_aug, y_val, val_clusters
    )

    _lap("5 cluster classifiers")
    # Step 6: Create and Train Ensemble Models
    logger.info("\nStep 6: Creating and training ensemble models...")
    ensemble_manager = ClusterEnsembleManager(client_id=client_id)
    ensemble_manager.create_cluster_ensembles(classifiers)

    # Prepare cluster-wise data for ensemble training
    X_train_dict = {}
    y_train_dict = {}
    X_val_dict = {}
    y_val_dict = {}

    for cluster_id in np.unique(train_clusters):
        train_mask = train_clusters == cluster_id
        val_mask = val_clusters == cluster_id

        if train_mask.sum() > 0:
            X_train_dict[cluster_id] = X_train_aug[train_mask]
            y_train_dict[cluster_id] = y_train[train_mask]

        if val_mask.sum() > 0:
            X_val_dict[cluster_id] = X_val_aug[val_mask]
            y_val_dict[cluster_id] = y_val[val_mask]

    ensemble_manager.fit_all_ensembles(X_train_dict, y_train_dict, X_val_dict, y_val_dict)

    # ---- Soft MoE path (replaces hard clustering + ensemble) ----
    if use_moe:
        from models.mixture_of_experts import SoftMixtureOfExperts
        logger.info(
            "\nStep 5b: Training Soft Mixture of Experts "
            f"({MOE_CONFIG['n_experts']} experts, {MOE_CONFIG['joint_iterations']} EM iterations)..."
        )
        moe = SoftMixtureOfExperts(n_experts=MOE_CONFIG['n_experts'])
        moe.fit(X_train_aug, y_train, X_val_aug, y_val)
        moe.save(client_paths['models_dir'] / 'moe')
        logger.info("Soft MoE trained and saved")

    _lap("6 ensembles")
    # Step 7: Train Anomaly Detector
    logger.info("\nStep 7: Training anomaly detector...")
    anomaly_detector = AnomalyDetector()
    anomaly_detector.fit(X_train_aug)
    anomaly_detector.save(client_paths['models_dir'] / 'anomaly_detector.pkl')

    _lap("7 anomaly detector")
    # Step 8: Evaluate on Test Set
    logger.info("\nStep 8: Evaluating on test set...")
    test_predictions = ensemble_manager.predict(X_test_aug, test_clusters)

    from utils.metrics import calculate_classification_metrics, print_classification_report

    # Decode predictions
    target_encoder = preprocessor.label_encoders['target']
    y_test_decoded = target_encoder.inverse_transform(y_test)
    y_pred_decoded = target_encoder.inverse_transform(test_predictions)

    metrics = calculate_classification_metrics(y_test, test_predictions)
    _store(rs.log_metrics, run_id, {**metrics, 'n_test': len(y_test), 'n_train': len(y_train)},
           scope='test', client_id=client_id)
    _store(rs.log_predictions, run_id, y_test_decoded, y_pred_decoded, None,
           scope='test', client_id=client_id)
    logger.info("\n" + "="*80)
    logger.info("TEST SET RESULTS")
    logger.info("="*80)
    for metric, value in metrics.items():
        logger.info(f"{metric}: {value:.4f}")

    # Get unique classes in test set for classification report
    unique_test_classes = np.unique(y_test)
    test_target_names = [target_encoder.classes_[i] for i in unique_test_classes]
    print_classification_report(y_test, test_predictions, target_names=test_target_names)

    # Step 9: Evaluate per cluster
    logger.info("\nStep 9: Evaluating per-cluster performance...")
    cluster_results = trainer.evaluate_all_clusters(X_test_aug, y_test, test_clusters)

    for cluster_id, results in cluster_results.items():
        logger.info(f"\nCluster {cluster_id} Results:")
        for model_type, model_metrics in results.items():
            _store(rs.log_metrics, run_id, model_metrics,
                   scope=f'cluster_{cluster_id}/{model_type}', client_id=client_id)
            logger.info(f"  {model_type}: Accuracy={model_metrics['test_accuracy']:.4f}")

    # Step 9b: Conformal Predictor calibration (optional)
    if CONFORMAL_CONFIG.get('enabled', False):
        from prediction.conformal import ConformalPredictor
        logger.info("\nStep 9b: Calibrating conformal predictor...")

        cal_frac = CONFORMAL_CONFIG.get('calibration_split', 0.15)
        n_cal = max(10, int(len(X_val_aug) * cal_frac))
        cal_idx = np.random.choice(len(X_val_aug), n_cal, replace=False)

        # Get probability predictions on calibration subset
        cal_probas = ensemble_manager.predict_proba(X_val_aug[cal_idx], val_clusters[cal_idx])
        cal_labels = y_val[cal_idx]

        conformal = ConformalPredictor(significance=CONFORMAL_CONFIG['significance'])
        conformal.calibrate(cal_probas, cal_labels)
        conformal.save(client_paths['models_dir'] / 'conformal_predictor.pkl')

        # Evaluate on test set
        test_probas = ensemble_manager.predict_proba(X_test_aug, test_clusters)
        cov = conformal.coverage(test_probas, y_test)
        eff = conformal.efficiency(test_probas)
        logger.info(f"Conformal coverage: {cov:.4f} (target >= {1 - CONFORMAL_CONFIG['significance']:.2f})")
        logger.info(f"Conformal avg set size: {eff:.2f}")
        _store(rs.log_metrics, run_id, {'coverage': cov, 'avg_set_size': eff,
               'target_coverage': 1 - CONFORMAL_CONFIG['significance']},
               scope='conformal', client_id=client_id)

    _lap("8-9 evaluation and conformal")
    if run_id:
        _store(rs.finish_run, run_id, _t_start)
    _store(rs.refresh_claim_aggregates, client_id)

    logger.info("\n" + "="*80)
    logger.info("TRAINING COMPLETE!")
    logger.info("="*80)
    logger.info("Models saved to: " + str(Path(__file__).parent / 'data' / 'models'))


def train_local_round(
    client_id: str,
    global_trunk_weights,
    n_local_epochs: int = None,
    mu: float = None,
    dp_enabled: bool = False,
    dp_epsilon: float = None,
    dp_delta: float = None,
    dp_max_norm: float = None,
) -> dict:
    """
    Execute one FL round for this client.

    Thin wrapper over federation.client.local_training_round() so callers
    can import from train rather than from the federation package directly.

    Returns:
        Dict with client_id, weight_delta, n_samples — or None if client
        has no data or no local model.
    """
    from federation.client import local_training_round as _fl_round
    return _fl_round(
        client_id=client_id,
        global_trunk_weights=global_trunk_weights,
        n_local_epochs=n_local_epochs,
        mu=mu,
        dp_enabled=dp_enabled,
        dp_epsilon=dp_epsilon,
        dp_delta=dp_delta,
        dp_max_norm=dp_max_norm,
    )


def main():
    """Main training entry point"""
    parser = argparse.ArgumentParser(description='Train Healthcare Claims Denial Prediction System with GPU Acceleration')
    parser.add_argument('--data-file', type=str, help='Path to data file (Excel or CSV)')
    parser.add_argument('--skip-data-load', action='store_true', help='Skip loading data (use existing DB)')
    parser.add_argument('--log-file', type=str, default='training.log', help='Log file name')
    parser.add_argument('--use-multiprocessing', action='store_true',
                       help='Use multiprocessing for parallel cluster training (default: False for GPU)')
    parser.add_argument('--n-jobs', type=int, default=-1,
                       help='Number of parallel jobs for multiprocessing (-1 for all CPUs)')
    parser.add_argument('--client-id', type=str, default='default',
                       help='Client identifier for model and data isolation (default: default)')
    parser.add_argument('--skip-embedding', action='store_true',
                       help='Load existing embedding model instead of training from scratch '
                            '(use after federated-train to preserve the global trunk)')
    parser.add_argument('--contrastive', action='store_true',
                       help='Use supervised contrastive pretraining (SupConLoss) '
                            'instead of standard cross-entropy embedding training')
    parser.add_argument('--text-embeddings', action='store_true',
                       help='Encode denial_reason text (ClinicalBERT/TF-IDF) and append to features')
    parser.add_argument('--use-moe', action='store_true',
                       help='Train Soft Mixture of Experts instead of hard K-means + cluster classifiers')

    args = parser.parse_args()

    # Setup logging
    setup_logging(args.log_file)

    try:
        import numpy as np
        train_complete_pipeline(
            args.data_file, args.skip_data_load,
            args.use_multiprocessing, args.n_jobs,
            client_id=args.client_id,
            skip_embedding=args.skip_embedding,
            use_contrastive=args.contrastive,
            use_text_embeddings=args.text_embeddings,
            use_moe=args.use_moe,
        )
    except Exception as e:
        logger.error(f"Training failed: {e}", exc_info=True)
        sys.exit(1)


if __name__ == '__main__':
    main()
