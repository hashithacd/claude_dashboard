"""
Main application entry point for Healthcare Claims Denial Prediction System
Provides CLI interface for training and prediction
"""
import sys
import argparse
import logging
from pathlib import Path
import pandas as pd

# Add src to path
sys.path.insert(0, str(Path(__file__).parent))

from utils.logger import setup_logging
from database import init_database, load_initial_data, db_manager
from prediction import PredictionPipeline
from train import train_complete_pipeline, train_local_round

logger = logging.getLogger(__name__)


def apply_column_mapping(df: pd.DataFrame) -> pd.DataFrame:
    """
    Apply column mapping to transform input data to expected format

    Args:
        df: Input DataFrame

    Returns:
        Transformed DataFrame
    """
    # Column mapping for different data formats
    column_mapping = {
        'case_id': 'claim_id',
        'client_key': 'subscriber_id',
        'insurance_name': 'carrier_name',
        'dos': 'service_date',
        'action': 'denial_category',
        'primary_dx': 'diagnosis_code',
        'patientState': 'subscriber_state',
        'doctor_profile': 'provider_id',
        'denial': 'denial_reason',
        'touchedCount': 'touch_count'
    }

    # Check if mapping is needed
    needs_mapping = any(col in df.columns for col in column_mapping.keys())

    if needs_mapping:
        logger.info("Applying column mapping to dataset...")

        # Create a copy to avoid modifying original
        df = df.copy()

        # Rename columns based on mapping
        rename_dict = {}
        for old_col, new_col in column_mapping.items():
            if old_col in df.columns:
                rename_dict[old_col] = new_col

        df.rename(columns=rename_dict, inplace=True)
        logger.info(f"Mapped columns: {list(rename_dict.keys())} -> {list(rename_dict.values())}")

        # Add insurance_name as payer_id if not present
        if 'carrier_name' in df.columns and 'payer_id' not in df.columns:
            df['payer_id'] = df['carrier_name']

        # Set default values for missing categorical columns
        if 'procedure_code' not in df.columns:
            df['procedure_code'] = 'UNKNOWN'

        if 'place_of_service' not in df.columns:
            df['place_of_service'] = '11'  # Default: Office

        # Set default values for missing numerical columns
        # Use actual numbers instead of None to avoid issues in feature engineering
        if 'claim_amount' not in df.columns:
            df['claim_amount'] = 0.0

        if 'allowed_amount' not in df.columns:
            df['allowed_amount'] = 0.0

        if 'paid_amount' not in df.columns:
            df['paid_amount'] = 0.0

        if 'subscriber_age' not in df.columns:
            df['subscriber_age'] = 35  # Default age

        if 'subscriber_gender' not in df.columns:
            df['subscriber_gender'] = 'U'  # Unknown

        if 'service_duration' not in df.columns:
            df['service_duration'] = 1

        if 'units' not in df.columns:
            df['units'] = 1

        if 'days_to_process' not in df.columns:
            df['days_to_process'] = 0

        # Set default values for missing date columns
        if 'submission_date' not in df.columns and 'service_date' in df.columns:
            df['submission_date'] = df['service_date']

        if 'processed_date' not in df.columns and 'service_date' in df.columns:
            df['processed_date'] = df['service_date']

        # Set denial_status based on whether there's a denial_category
        if 'denial_status' not in df.columns:
            df['denial_status'] = 'DENIED'
            if 'denial_category' in df.columns:
                df.loc[df['denial_category'] == 'DEFAULT', 'denial_status'] = 'PAID'

        logger.info(f"Transformed dataset shape: {df.shape}")

    return df


def predict_from_file(input_file: str, output_file: str = None, save_to_db: bool = False,
                      client_id: str = 'default',
                      use_conformal: bool = False,
                      conformal_significance: float = 0.1):
    """
    Make predictions from input file

    Args:
        input_file: Path to input file (CSV or Excel)
        output_file: Path to save predictions (optional)
        save_to_db: Whether to save predictions to database
    """
    logger.info("="*80)
    logger.info("HEALTHCARE CLAIMS DENIAL PREDICTION - INFERENCE")
    logger.info(f"CLIENT: {client_id}")
    logger.info("="*80)

    # Load prediction pipeline for the specified client
    logger.info("\nLoading trained models...")
    pipeline = PredictionPipeline(client_id=client_id)
    pipeline.load_models()

    # Read input file
    logger.info(f"\nReading claims from {input_file}...")
    if input_file.endswith('.csv'):
        df = pd.read_csv(input_file)
    elif input_file.endswith('.xlsx') or input_file.endswith('.xls'):
        df = pd.read_excel(input_file)
    else:
        raise ValueError(f"Unsupported file format: {input_file}")

    logger.info(f"Loaded {len(df)} claims")

    # Apply column mapping if needed (transform input format to expected format)
    df = apply_column_mapping(df)
    logger.info("Applied column mapping to input data")

    # Make predictions
    logger.info("\nMaking predictions...")
    results = pipeline.predict(df, return_proba=True)

    # Conformal prediction sets (optional)
    if use_conformal:
        from prediction.conformal import ConformalPredictor
        from config.config import get_client_paths
        conformal_path = get_client_paths(client_id)['models_dir'] / 'conformal_predictor.pkl'
        if conformal_path.exists():
            conformal = ConformalPredictor(significance=conformal_significance)
            conformal.load(conformal_path)
            prob_cols = [c for c in results.columns if c.startswith('prob_')]
            if prob_cols:
                probas = results[prob_cols].values
                sets = conformal.predict_set(probas)
                results['prediction_set'] = [
                    [prob_cols[i].replace('prob_', '') for i in s] for s in sets
                ]
                results['set_size'] = [len(s) for s in sets]
                logger.info(
                    f"Conformal prediction sets added "
                    f"(avg size={results['set_size'].mean():.2f}, "
                    f"α={conformal_significance})"
                )
        else:
            logger.warning(
                "No conformal predictor found. Train with --conformal flag first. "
                "Skipping conformal sets."
            )

    # Display sample results
    logger.info("\nSample predictions:")
    logger.info("\n" + results.head(10).to_string())

    # Summary statistics
    logger.info("\n" + "="*80)
    logger.info("PREDICTION SUMMARY")
    logger.info("="*80)
    logger.info(f"Total claims processed: {len(results)}")
    logger.info(f"Predicted denials: {(results['predicted_category'] != 'PAID').sum()}")
    logger.info(f"Average confidence score: {results['confidence_score'].mean():.4f}")
    logger.info(f"Anomalies detected: {results['is_anomaly'].sum()}")

    logger.info("\nPrediction distribution:")
    logger.info(results['predicted_category'].value_counts().to_string())

    # Save results
    if output_file:
        logger.info(f"\nSaving results to {output_file}...")
        if output_file.endswith('.csv'):
            results.to_csv(output_file, index=False)
        elif output_file.endswith('.xlsx'):
            results.to_excel(output_file, index=False)
        logger.info("Results saved successfully")

    # Save to database if requested
    if save_to_db:
        logger.info("\nSaving predictions to database...")
        pipeline.save_predictions_to_database(results)
        logger.info("Predictions saved to database")

    logger.info("\n" + "="*80)
    logger.info("PREDICTION COMPLETE!")
    logger.info("="*80)

    return results


def predict_single(claim_data: dict):
    """
    Predict for a single claim

    Args:
        claim_data: Dictionary with claim attributes
    """
    logger.info("Making prediction for single claim...")

    # Load pipeline
    pipeline = PredictionPipeline()
    pipeline.load_models()

    # Make prediction
    result = pipeline.predict_single_claim(claim_data)

    logger.info("\nPrediction Result:")
    logger.info("="*80)
    for key, value in result.items():
        logger.info(f"{key}: {value}")
    logger.info("="*80)

    return result




def run_federated_training(
    clients: list,
    n_rounds: int,
    local_epochs: int,
    client_fraction: float,
    fedprox_mu: float,
    dp_enabled: bool,
    dp_epsilon: float,
    dp_delta: float,
    dp_max_norm: float,
    retrain_classifiers: bool,
):
    """
    Orchestrate federated training across multiple clients, then optionally
    retrain each client's local cluster classifiers with the improved trunk.

    Args:
        clients:             List of client_id strings.
        n_rounds:            Number of global aggregation rounds.
        local_epochs:        Local training epochs per round per client.
        client_fraction:     Fraction of clients selected each round.
        fedprox_mu:          FedProx proximal weight μ (0 = FedAvg).
        dp_enabled:          Apply differential privacy to weight deltas.
        dp_epsilon:          Privacy budget ε.
        dp_delta:            DP failure probability δ.
        dp_max_norm:         L2 clipping bound.
        retrain_classifiers: If True, retrain each client's local classifiers
                             immediately after federation completes, using the
                             globally-improved embedding trunk.
    """
    from federation.server import FederationServer
    from federation.privacy import compute_privacy_cost

    logger.info("=" * 80)
    logger.info("FEDERATED LEARNING — HEALTHCARE CLAIMS DENIAL PREDICTION")
    logger.info("=" * 80)
    logger.info(f"  Clients          : {clients}")
    logger.info(f"  Rounds           : {n_rounds}")
    logger.info(f"  Local epochs     : {local_epochs}")
    logger.info(f"  Client fraction  : {client_fraction}")
    logger.info(f"  FedProx μ        : {fedprox_mu}")
    if dp_enabled:
        cost = compute_privacy_cost(
            n_clients=len(clients),
            n_rounds=n_rounds,
            epsilon_per_round=dp_epsilon,
            delta_dp=dp_delta,
        )
        logger.info(f"  Diff. Privacy    : ON  ε={dp_epsilon}, δ={dp_delta}, S={dp_max_norm}")
        logger.info(f"  Total ε (advanced composition) ≈ {cost['epsilon_total_advanced']:.4f}")
    else:
        logger.info("  Diff. Privacy    : OFF")
    logger.info("=" * 80)

    server = FederationServer(
        client_ids=clients,
        n_rounds=n_rounds,
        client_fraction=client_fraction,
        local_epochs=local_epochs,
        mu=fedprox_mu,
        dp_enabled=dp_enabled,
        dp_epsilon=dp_epsilon,
        dp_delta=dp_delta,
        dp_max_norm=dp_max_norm,
    )

    server.train()

    logger.info("\n" + server.summary())

    # After federation: retrain local cluster classifiers using the improved trunk
    if retrain_classifiers:
        logger.info(
            "\nRetraining local classifiers for each client "
            "using the globally-improved embedding trunk..."
        )
        for client_id in clients:
            logger.info(f"\n--- Retraining classifiers for client '{client_id}' ---")
            try:
                train_complete_pipeline(
                    data_file=None,
                    skip_data_load=True,     # data already loaded
                    skip_embedding=True,     # preserve the global trunk
                    client_id=client_id,
                )
            except Exception as exc:
                logger.error(
                    f"Classifier retraining failed for '{client_id}': {exc}",
                    exc_info=True,
                )

    logger.info("\n" + "=" * 80)
    logger.info("FEDERATED TRAINING COMPLETE")
    logger.info("=" * 80)


def list_clients():
    """List all clients that have trained models"""
    from config.config import MODELS_DIR

    logger.info("="*80)
    logger.info("REGISTERED CLIENTS")
    logger.info("="*80)

    clients = [d.name for d in MODELS_DIR.iterdir() if d.is_dir()]

    if not clients:
        logger.info("No client models found. Train a model first with --client-id.")
    else:
        for client in sorted(clients):
            model_files = list((MODELS_DIR / client).glob('*.pkl')) + \
                          list((MODELS_DIR / client).glob('*.h5'))
            logger.info(f"  {client:20s}  ({len(model_files)} model files)")

    logger.info("="*80)


def show_database_stats_for_client(client_id: str = 'default'):
    """Show database statistics filtered by client"""
    logger.info("="*80)
    logger.info(f"DATABASE STATISTICS — CLIENT: {client_id}")
    logger.info("="*80)

    from database.models import Claim, Carrier, ClusterInfo, DenialCategory
    from sqlalchemy import func

    with db_manager.session_scope() as session:
        total_claims = session.query(Claim).filter(Claim.client_id == client_id).count()

        if total_claims == 0:
            logger.info(f"No data found for client '{client_id}'.")
            return

        denied_claims = session.query(Claim).filter(
            Claim.client_id == client_id, Claim.denial_status == 'DENIED'
        ).count()
        paid_claims = session.query(Claim).filter(
            Claim.client_id == client_id, Claim.denial_status == 'PAID'
        ).count()
        total_carriers = session.query(Carrier).filter(Carrier.client_id == client_id).count()
        total_clusters = session.query(ClusterInfo).filter(ClusterInfo.client_id == client_id).count()

        logger.info(f"Total Claims: {total_claims}")
        logger.info(f"  - Denied: {denied_claims}")
        logger.info(f"  - Paid:   {paid_claims}")
        if total_claims > 0:
            logger.info(f"  - Denial Rate: {denied_claims/total_claims*100:.2f}%")
        logger.info(f"\nTotal Carriers: {total_carriers}")
        logger.info(f"Total Clusters: {total_clusters}")

        logger.info("\nTop Denial Categories:")
        top_categories = session.query(
            Claim.denial_category,
            func.count(Claim.id).label('count')
        ).filter(
            Claim.client_id == client_id,
            Claim.denial_status == 'DENIED'
        ).group_by(Claim.denial_category).order_by(func.count(Claim.id).desc()).limit(10).all()

        for category, count in top_categories:
            if category:
                logger.info(f"  {category}: {count}")

    logger.info("="*80)


def main():
    """Main CLI entry point"""
    parser = argparse.ArgumentParser(
        description='Healthcare Claims Denial Prediction System',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Train for a specific client
  python app.py train --client-id hospital_a --data-file data/dataset.xlsx

  # Make predictions for a client
  python app.py predict --client-id hospital_a --input claims.csv --output predictions.csv

  # Show stats for a client
  python app.py stats --client-id hospital_a

  # List all clients with trained models
  python app.py list-clients

  # Initialize database and load data for a client
  python app.py init-db --client-id hospital_a --data-file data/dataset.xlsx

  # Federated training across multiple clients (FedProx, 10 rounds)
  python app.py federated-train \\
      --clients hospital_a,hospital_b,hospital_c \\
      --rounds 10 --local-epochs 5 --fedprox-mu 0.01

  # Federated training with differential privacy (epsilon=1.0)
  python app.py federated-train \\
      --clients hospital_a,hospital_b \\
      --rounds 10 --epsilon 1.0 --retrain-classifiers
        """
    )

    subparsers = parser.add_subparsers(dest='command', help='Command to execute')

    # Train command
    train_parser = subparsers.add_parser('train', help='Train the prediction models with GPU acceleration')
    train_parser.add_argument('--data-file', type=str, help='Path to training data file')
    train_parser.add_argument('--skip-data-load', action='store_true', help='Skip loading data')
    train_parser.add_argument('--use-multiprocessing', action='store_true',
                             help='Use multiprocessing for parallel cluster training (default: False for GPU)')
    train_parser.add_argument('--n-jobs', type=int, default=-1,
                             help='Number of parallel jobs for multiprocessing (-1 for all CPUs)')
    train_parser.add_argument('--client-id', type=str, default='default',
                             help='Client identifier for model and data isolation')
    train_parser.add_argument('--skip-embedding', action='store_true',
                             help='Load existing embedding model (use after federated-train)')
    train_parser.add_argument('--contrastive', action='store_true',
                             help='Use SupCon contrastive pretraining for the embedding network')
    train_parser.add_argument('--text-embeddings', action='store_true',
                             help='Append ClinicalBERT encoding of denial_reason to features')
    train_parser.add_argument('--use-moe', action='store_true',
                             help='Train Soft Mixture of Experts instead of hard cluster classifiers')

    # Predict command
    predict_parser = subparsers.add_parser('predict', help='Make predictions')
    predict_parser.add_argument('--input', '-i', required=True, help='Input file with claims')
    predict_parser.add_argument('--output', '-o', help='Output file for predictions')
    predict_parser.add_argument('--save-db', action='store_true', help='Save predictions to database')
    predict_parser.add_argument('--client-id', type=str, default='default',
                               help='Client identifier to load the correct trained models')
    predict_parser.add_argument('--conformal', action='store_true',
                               help='Return conformal prediction sets with coverage guarantee')
    predict_parser.add_argument('--significance', type=float, default=0.1,
                               help='Conformal significance level α (default 0.1 → 90%% coverage)')

    # Stats command
    stats_parser = subparsers.add_parser('stats', help='Show database statistics')
    stats_parser.add_argument('--client-id', type=str, default='default',
                             help='Client identifier to filter statistics')

    # List-clients command
    # Knowledge-graph evaluations (the final method of the dissertation)
    for _name, _help in (('kg-evaluate', 'Knowledge graph: chronological evaluation of the drill-down paths per hospital'),
                         ('kg-federated', 'Knowledge graph: local, federated (carrier-level counts) and centralised comparison'),
                         ('kg-conformal', 'Knowledge graph: conformal sets with coverage by carrier size')):
        _p = subparsers.add_parser(_name, help=_help)
        _p.add_argument('--client-id', type=str, default='default', help='Client whose denied claims are used')
        _p.add_argument('--top-states', type=int, default=5, help='Number of subscriber states used as hospitals')
        if _name != 'kg-conformal':
            _p.add_argument('--out', type=str, default=None, help='Write the results to this JSON file')

    subparsers.add_parser('list-clients', help='List all clients with trained models')

    # Init DB command
    init_parser = subparsers.add_parser('init-db', help='Initialize database')
    init_parser.add_argument('--data-file', type=str, help='Path to data file to load')
    init_parser.add_argument('--client-id', type=str, default='default',
                            help='Client identifier for data isolation')

    # FL experiment command
    exp_parser = subparsers.add_parser(
        'fl-experiment',
        help='Compare isolated baseline vs FL training across clients'
    )
    exp_parser.add_argument('--clients', required=True,
                            help='Comma-separated client IDs')
    exp_parser.add_argument('--rounds', type=int, default=10)
    exp_parser.add_argument('--local-epochs', type=int, default=5)
    exp_parser.add_argument('--ablation', action='store_true',
                            help='Run μ/ε ablation sweep')
    exp_parser.add_argument('--output-dir', type=str, default='experiments',
                            help='Directory to save experiment results')

    # Federated train command
    fl_parser = subparsers.add_parser(
        'federated-train',
        help='Run federated learning across multiple clients (FedProx + optional DP)'
    )
    fl_parser.add_argument(
        '--clients', required=True,
        help='Comma-separated list of client IDs, e.g. hospital_a,hospital_b'
    )
    fl_parser.add_argument(
        '--rounds', type=int, default=None,
        help='Number of global aggregation rounds (default: FEDERATION_CONFIG value)'
    )
    fl_parser.add_argument(
        '--local-epochs', type=int, default=None,
        help='Local training epochs per client per round (default: FEDERATION_CONFIG value)'
    )
    fl_parser.add_argument(
        '--client-fraction', type=float, default=None,
        help='Fraction of clients selected each round, 0.0-1.0 (default: 1.0 = all)'
    )
    fl_parser.add_argument(
        '--fedprox-mu', type=float, default=None,
        help='FedProx proximal term weight μ. 0 = standard FedAvg (default: 0.01)'
    )
    fl_parser.add_argument(
        '--epsilon', type=float, default=None,
        help='Differential privacy budget ε. Omit to disable DP.'
    )
    fl_parser.add_argument(
        '--delta', type=float, default=None,
        help='DP failure probability δ (default: 1e-5). Only used when --epsilon is set.'
    )
    fl_parser.add_argument(
        '--dp-max-norm', type=float, default=None,
        help='L2 clipping bound for DP sensitivity (default: 1.0)'
    )
    fl_parser.add_argument(
        '--retrain-classifiers', action='store_true',
        help='After federation, retrain each client\'s local cluster classifiers '
             'using the improved global embedding trunk'
    )

    # Common arguments
    parser.add_argument('--log-file', type=str, help='Log file name')

    args = parser.parse_args()

    # Setup logging
    log_file = args.log_file or f'{args.command or "app"}.log'
    setup_logging(log_file)

    try:
        client_id = getattr(args, 'client_id', 'default')

        if args.command == 'train':
            use_mp = getattr(args, 'use_multiprocessing', False)
            n_jobs = getattr(args, 'n_jobs', -1)
            train_complete_pipeline(
                args.data_file,
                getattr(args, 'skip_data_load', False),
                use_mp, n_jobs,
                client_id=client_id,
                skip_embedding=getattr(args, 'skip_embedding', False),
                use_contrastive=getattr(args, 'contrastive', False),
                use_text_embeddings=getattr(args, 'text_embeddings', False),
                use_moe=getattr(args, 'use_moe', False),
            )

        elif args.command == 'predict':
            predict_from_file(
                args.input, args.output, args.save_db,
                client_id=client_id,
                use_conformal=getattr(args, 'conformal', False),
                conformal_significance=getattr(args, 'significance', 0.1),
            )

        elif args.command == 'stats':
            show_database_stats_for_client(client_id=client_id)

        elif args.command == 'list-clients':
            list_clients()

        elif args.command == 'init-db':
            logger.info(f"Initializing database for client '{client_id}'...")
            init_database()
            if args.data_file:
                logger.info(f"Loading data from {args.data_file}...")
                load_initial_data(args.data_file, client_id=client_id)
            logger.info("Database initialized successfully")

        elif args.command == 'fl-experiment':
            from federation.experiments import FLExperiment
            clients = [c.strip() for c in args.clients.split(',') if c.strip()]
            exp = FLExperiment(
                client_ids=clients,
                n_rounds=args.rounds,
                local_epochs=args.local_epochs,
                output_dir=args.output_dir,
            )
            baseline = exp.run_baseline()
            fl_results = exp.run_fl_rounds(mu=0.01)
            exp.compare(baseline, fl_results)
            exp.plot_convergence(fl_results)
            if args.ablation:
                ablation = exp.run_ablation()
                exp.privacy_utility_report(ablation)

        elif args.command == 'federated-train':
            from config.config import FEDERATION_CONFIG
            clients = [c.strip() for c in args.clients.split(',') if c.strip()]
            if len(clients) < 2:
                logger.error("federated-train requires at least 2 clients.")
                sys.exit(1)

            dp_on = args.epsilon is not None
            run_federated_training(
                clients=clients,
                n_rounds=args.rounds or FEDERATION_CONFIG['n_rounds'],
                local_epochs=args.local_epochs or FEDERATION_CONFIG['local_epochs'],
                client_fraction=args.client_fraction or FEDERATION_CONFIG['client_fraction'],
                fedprox_mu=args.fedprox_mu if args.fedprox_mu is not None
                           else FEDERATION_CONFIG['fedprox_mu'],
                dp_enabled=dp_on,
                dp_epsilon=args.epsilon or FEDERATION_CONFIG['dp_epsilon'],
                dp_delta=args.delta or FEDERATION_CONFIG['dp_delta'],
                dp_max_norm=args.dp_max_norm or FEDERATION_CONFIG['dp_max_grad_norm'],
                retrain_classifiers=args.retrain_classifiers,
            )

        elif args.command in ('kg-evaluate', 'kg-federated', 'kg-conformal'):
            import runpy
            forwarded = ['--client', args.client_id, '--top-states', str(args.top_states)]
            if getattr(args, 'out', None):
                forwarded += ['--out', args.out]
            if args.command == 'kg-conformal':
                forwarded = ['--client', args.client_id, '--top-states', str(args.top_states)]
                sys.argv = ['kg_conformal.py'] + forwarded
                runpy.run_path(str(Path(__file__).resolve().parent.parent / 'experiments' / 'kg_conformal.py'), run_name='__main__')
            else:
                from knowledge_graph import evaluate as kg_evaluate, federated as kg_federated
                sys.argv = [args.command] + forwarded
                (kg_evaluate if args.command == 'kg-evaluate' else kg_federated).main()

        else:
            parser.print_help()

    except Exception as e:
        logger.error(f"Error: {e}", exc_info=True)
        sys.exit(1)


if __name__ == '__main__':
    main()
