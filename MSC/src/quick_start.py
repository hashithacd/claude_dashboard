"""
Quick start example for Healthcare Claims Denial Prediction System

This script demonstrates how to use the system programmatically
"""
import sys
from pathlib import Path
import pandas as pd
import numpy as np

# Add src to path
sys.path.insert(0, str(Path(__file__).parent))

from utils.logger import setup_logging
from database import init_database, load_initial_data, db_manager
from database.models import Claim
from preprocessing import DataPreprocessor
from models.clustering import perform_carrier_clustering
from models.classification import ClusterSpecificClassifierTrainer, ClusterEnsembleManager
from prediction import PredictionPipeline

import logging

logger = logging.getLogger(__name__)


def generate_sample_data(n_samples=1000):
    """
    Generate sample claims data for testing

    Args:
        n_samples: Number of sample claims to generate

    Returns:
        pandas DataFrame with sample claims
    """
    np.random.seed(42)

    carriers = ['Blue Cross', 'Aetna', 'UnitedHealthcare', 'Cigna', 'Humana']
    payers = ['BCBS001', 'AET001', 'UHC001', 'CIG001', 'HUM001']
    procedures = ['99213', '99214', '99215', '99385', '99386']
    diagnoses = ['Z00.00', 'M54.5', 'E11.9', 'I10', 'J44.9']
    denial_categories = ['NO_AUTH', 'NON_COVERED', 'DUPLICATE', 'CODING_ERROR', 'TIMELY_FILING']

    data = {
        'claim_id': [f'CLM_{i:06d}' for i in range(n_samples)],
        'subscriber_id': [f'SUB_{np.random.randint(1000, 9999)}' for _ in range(n_samples)],
        'payer_id': np.random.choice(payers, n_samples),
        'carrier_name': np.random.choice(carriers, n_samples),
        'provider_id': [f'PRV_{np.random.randint(100, 999)}' for _ in range(n_samples)],
        'procedure_code': np.random.choice(procedures, n_samples),
        'diagnosis_code': np.random.choice(diagnoses, n_samples),
        'place_of_service': np.random.choice(['Office', 'Hospital', 'Home'], n_samples),
        'claim_amount': np.random.uniform(50, 5000, n_samples).round(2),
        'allowed_amount': np.random.uniform(40, 4500, n_samples).round(2),
        'paid_amount': np.random.uniform(30, 4000, n_samples).round(2),
        'service_date': pd.date_range('2023-01-01', periods=n_samples, freq='H'),
        'submission_date': pd.date_range('2023-01-02', periods=n_samples, freq='H'),
        'subscriber_gender': np.random.choice(['M', 'F'], n_samples),
        'subscriber_age': np.random.randint(18, 85, n_samples),
        'subscriber_state': np.random.choice(['CA', 'NY', 'TX', 'FL', 'IL'], n_samples),
        'service_duration': np.random.randint(1, 30, n_samples),
        'units': np.random.randint(1, 10, n_samples),
        'denial_status': np.random.choice(['DENIED', 'PAID'], n_samples, p=[0.15, 0.85]),
        'denial_category': None
    }

    df = pd.DataFrame(data)

    # Set denial category for denied claims
    denied_mask = df['denial_status'] == 'DENIED'
    df.loc[denied_mask, 'denial_category'] = np.random.choice(denial_categories, denied_mask.sum())

    return df


def quick_start_example():
    """Run a quick start example"""
    logger.info("="*80)
    logger.info("QUICK START EXAMPLE")
    logger.info("="*80)

    # Step 1: Setup
    logger.info("\n1. Setting up environment...")
    setup_logging('quick_start.log')

    # Step 2: Initialize database
    logger.info("\n2. Initializing database...")
    init_database()

    # Step 3: Generate and load sample data
    logger.info("\n3. Generating sample data...")
    sample_data = generate_sample_data(n_samples=1000)
    logger.info(f"Generated {len(sample_data)} sample claims")

    # Save to Excel for demonstration
    sample_file = Path('data') / 'sample_claims.xlsx'
    sample_file.parent.mkdir(exist_ok=True)
    sample_data.to_excel(sample_file, index=False)
    logger.info(f"Saved sample data to {sample_file}")

    # Load into database
    logger.info("\n4. Loading data into database...")
    from database.data_loader import DataLoader
    loader = DataLoader()
    count = loader.load_from_excel(sample_file)
    loader.load_carriers_from_claims()
    loader.load_denial_categories_from_claims()

    # Get summary
    summary = loader.get_data_summary()
    logger.info(f"\nData Summary: {summary}")

    # Step 4: Quick preprocessing example
    logger.info("\n5. Preprocessing data...")
    preprocessor = DataPreprocessor()
    df_processed = preprocessor.preprocess_pipeline(fit=True)
    logger.info(f"Preprocessed data shape: {df_processed.shape}")

    # Step 5: Quick clustering example
    logger.info("\n6. Performing carrier clustering...")
    cluster_labels, carrier_features = perform_carrier_clustering()
    logger.info(f"Created {len(np.unique(cluster_labels))} clusters")

    # Step 6: Show some results
    logger.info("\n7. Sample Results:")
    logger.info("\nCarrier Clusters:")
    for i, row in carrier_features.head().iterrows():
        logger.info(f"  {row['carrier_name']}: Cluster {cluster_labels[i]}, "
                   f"Denial Rate: {row['denial_rate']:.2%}")

    logger.info("\n" + "="*80)
    logger.info("QUICK START COMPLETE!")
    logger.info("="*80)
    logger.info("\nNext steps:")
    logger.info("1. Run full training: python app.py train --skip-data-load")
    logger.info("2. Make predictions: python app.py predict --input sample_claims.xlsx")
    logger.info("3. View stats: python app.py stats")


def programmatic_example():
    """
    Example of using the system programmatically
    """
    logger.info("="*80)
    logger.info("PROGRAMMATIC USAGE EXAMPLE")
    logger.info("="*80)

    # Initialize
    setup_logging('programmatic.log')
    init_database()

    # Create a single claim for prediction
    new_claim = {
        'claim_id': 'TEST_001',
        'subscriber_id': 'SUB_1234',
        'payer_id': 'BCBS001',
        'carrier_name': 'Blue Cross',
        'provider_id': 'PRV_456',
        'procedure_code': '99213',
        'diagnosis_code': 'Z00.00',
        'place_of_service': 'Office',
        'claim_amount': 150.00,
        'allowed_amount': 140.00,
        'service_date': '2024-01-15',
        'submission_date': '2024-01-16',
        'subscriber_gender': 'M',
        'subscriber_age': 45,
        'subscriber_state': 'CA',
        'service_duration': 1,
        'units': 1
    }

    logger.info("\nSample claim:")
    for key, value in new_claim.items():
        logger.info(f"  {key}: {value}")

    logger.info("\nNote: To make predictions, first train the models:")
    logger.info("  python app.py train --data-file data/sample_claims.xlsx")
    logger.info("\nThen use the prediction pipeline:")
    logger.info("  python app.py predict --input new_claims.csv --output predictions.csv")


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='Quick start examples')
    parser.add_argument('--example', choices=['quick', 'programmatic'], default='quick',
                       help='Which example to run')

    args = parser.parse_args()

    if args.example == 'quick':
        quick_start_example()
    elif args.example == 'programmatic':
        programmatic_example()
