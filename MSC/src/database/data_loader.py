"""
Data loader to import data from Excel/CSV into the database
"""
import pandas as pd
import logging
from datetime import datetime
from pathlib import Path

from database.database import db_manager
from database.models import Claim, Carrier, DenialCategory
from config.config import DATA_DIR

logger = logging.getLogger(__name__)


class DataLoader:
    """Handles data loading from various sources into the database"""

    def __init__(self, client_id: str = 'default'):
        self.db_manager = db_manager
        self.client_id = client_id

        # Column mapping for different data formats
        self.column_mapping = {
            'case_id': 'claim_id',
            'client_key': 'subscriber_id',
            'insurance_name': 'carrier_name',
            'dos': 'service_date',
            'action': 'denial_category',  # Target variable
            'primary_dx': 'diagnosis_code',
            'patientState': 'subscriber_state',
            'doctor_profile': 'provider_id',
            'denial': 'denial_reason',
            'touchedCount': 'touch_count'
        }

    def _apply_column_mapping(self, df):
        """
        Apply column mapping to transform input data to expected format

        Args:
            df: Input DataFrame

        Returns:
            Transformed DataFrame
        """
        # Check if mapping is needed (if any source columns exist)
        needs_mapping = any(col in df.columns for col in self.column_mapping.keys())

        if needs_mapping:
            logger.info("Applying column mapping to dataset...")

            # Create a copy to avoid modifying original
            df = df.copy()

            # Rename columns based on mapping
            rename_dict = {}
            for old_col, new_col in self.column_mapping.items():
                if old_col in df.columns:
                    rename_dict[old_col] = new_col

            df.rename(columns=rename_dict, inplace=True)
            logger.info(f"Mapped columns: {list(rename_dict.keys())} -> {list(rename_dict.values())}")

            # Create unique claim_id by adding sequence number for duplicates
            if 'claim_id' in df.columns:
                # Group by claim_id and add sequence number
                df['claim_seq'] = df.groupby('claim_id').cumcount()
                # Create unique claim_id: original_id + '_' + sequence (only for duplicates)
                df['claim_id'] = df.apply(
                    lambda row: f"{row['claim_id']}_{row['claim_seq']}" if row['claim_seq'] > 0 else str(row['claim_id']),
                    axis=1
                )
                df.drop('claim_seq', axis=1, inplace=True)
                logger.info("Created unique claim_id for duplicate cases")

            # Add insurance_name as payer_id if not present
            if 'carrier_name' in df.columns and 'payer_id' not in df.columns:
                df['payer_id'] = df['carrier_name']

            # Set default values for missing required columns
            if 'procedure_code' not in df.columns:
                df['procedure_code'] = 'UNKNOWN'

            if 'place_of_service' not in df.columns:
                df['place_of_service'] = '11'  # Default: Office

            if 'claim_amount' not in df.columns:
                df['claim_amount'] = 0.0

            if 'submission_date' not in df.columns and 'service_date' in df.columns:
                # Assume submission is same as service date if not provided
                df['submission_date'] = df['service_date']

            if 'processed_date' not in df.columns and 'service_date' in df.columns:
                # Assume processed date is same as service date
                df['processed_date'] = df['service_date']

            # Set denial_status based on whether there's a denial_category
            if 'denial_status' not in df.columns:
                # If action is not 'DEFAULT' or 'PENDING_RESOLUTION', consider it as having some action
                # You can adjust this logic based on your business rules
                df['denial_status'] = 'DENIED'
                if 'denial_category' in df.columns:
                    # Mark as PAID if action is DEFAULT
                    df.loc[df['denial_category'] == 'DEFAULT', 'denial_status'] = 'PAID'

            logger.info(f"Transformed dataset shape: {df.shape}")
            logger.info(f"Final columns: {list(df.columns)}")

        return df

    def load_from_excel(self, file_path, sheet_name=None):
        """
        Load claims data from Excel file

        Args:
            file_path: Path to Excel file
            sheet_name: Sheet name to read (optional)

        Returns:
            Number of records loaded
        """
        try:
            logger.info(f"Loading data from Excel: {file_path}")

            # Read Excel file
            df = pd.read_excel(file_path, sheet_name=sheet_name or 0)
            logger.info(f"Read {len(df)} records from Excel")

            # Apply column mapping if needed
            df = self._apply_column_mapping(df)

            # Load data into database
            count = self._load_claims_from_dataframe(df)

            logger.info(f"Successfully loaded {count} claims into database")
            return count

        except Exception as e:
            logger.error(f"Error loading data from Excel: {e}")
            raise

    def load_from_csv(self, file_path):
        """
        Load claims data from CSV file

        Args:
            file_path: Path to CSV file

        Returns:
            Number of records loaded
        """
        try:
            logger.info(f"Loading data from CSV: {file_path}")

            # Read CSV file
            df = pd.read_csv(file_path)
            logger.info(f"Read {len(df)} records from CSV")

            # Apply column mapping if needed
            df = self._apply_column_mapping(df)

            # Load data into database
            count = self._load_claims_from_dataframe(df)

            logger.info(f"Successfully loaded {count} claims into database")
            return count

        except Exception as e:
            logger.error(f"Error loading data from CSV: {e}")
            raise

    def _load_claims_from_dataframe(self, df):
        """
        Internal method to load claims from pandas DataFrame

        Args:
            df: Pandas DataFrame with claims data

        Returns:
            Number of records loaded
        """
        count = 0
        skipped = 0

        with self.db_manager.session_scope() as session:
            for idx, row in df.iterrows():
                try:
                    claim_id = str(row.get('claim_id', f'CLM_{idx}'))

                    # Check if claim already exists for this client
                    existing_claim = session.query(Claim).filter_by(
                        client_id=self.client_id, claim_id=claim_id
                    ).first()
                    if existing_claim:
                        skipped += 1
                        if skipped % 1000 == 0:
                            logger.info(f"Skipped {skipped} duplicate records...")
                        continue

                    # Parse dates
                    service_date = self._parse_date(row.get('service_date'))
                    submission_date = self._parse_date(row.get('submission_date'))
                    processed_date = self._parse_date(row.get('processed_date'))

                    # Create Claim object
                    claim = Claim(
                        client_id=self.client_id,
                        claim_id=claim_id,
                        subscriber_id=str(row.get('subscriber_id', '')),
                        payer_id=str(row.get('payer_id', '')),
                        carrier_name=str(row.get('carrier_name', '')),
                        provider_id=str(row.get('provider_id', '')),
                        procedure_code=str(row.get('procedure_code', '')),
                        diagnosis_code=str(row.get('diagnosis_code', '')),
                        place_of_service=str(row.get('place_of_service', '')),
                        claim_amount=float(row.get('claim_amount', 0)),
                        allowed_amount=float(row.get('allowed_amount', 0)) if pd.notna(row.get('allowed_amount')) else None,
                        paid_amount=float(row.get('paid_amount', 0)) if pd.notna(row.get('paid_amount')) else None,
                        service_date=service_date,
                        submission_date=submission_date,
                        processed_date=processed_date,
                        subscriber_gender=str(row.get('subscriber_gender', '')) if pd.notna(row.get('subscriber_gender')) else None,
                        subscriber_age=int(row.get('subscriber_age', 0)) if pd.notna(row.get('subscriber_age')) else None,
                        subscriber_state=str(row.get('subscriber_state', '')) if pd.notna(row.get('subscriber_state')) else None,
                        service_duration=int(row.get('service_duration', 0)) if pd.notna(row.get('service_duration')) else None,
                        units=int(row.get('units', 1)) if pd.notna(row.get('units')) else 1,
                        days_to_process=int(row.get('days_to_process', 0)) if pd.notna(row.get('days_to_process')) else None,
                        denial_status=str(row.get('denial_status', 'PENDING')),
                        denial_category=str(row.get('denial_category', '')) if pd.notna(row.get('denial_category')) else None,
                        denial_reason=str(row.get('denial_reason', '')) if pd.notna(row.get('denial_reason')) else None
                    )

                    session.add(claim)
                    count += 1

                    # Commit in batches
                    if count % 1000 == 0:
                        session.commit()
                        logger.info(f"Loaded {count} records...")

                except Exception as e:
                    logger.warning(f"Error loading row {idx}: {e}")
                    session.rollback()
                    continue

        logger.info(f"Data loading complete. Loaded: {count}, Skipped (duplicates): {skipped}")
        return count

    def load_carriers_from_claims(self):
        """
        Extract unique carriers from claims and populate carriers table

        Returns:
            Number of carriers loaded
        """
        try:
            with self.db_manager.session_scope() as session:
                # Get unique carriers from this client's claims
                carriers_data = session.query(
                    Claim.carrier_name,
                    Claim.payer_id
                ).filter(Claim.client_id == self.client_id).distinct().all()

                count = 0
                for carrier_name, payer_id in carriers_data:
                    # Check if carrier already exists for this client
                    existing = session.query(Carrier).filter_by(
                        client_id=self.client_id,
                        carrier_name=carrier_name,
                        payer_id=payer_id
                    ).first()

                    if not existing:
                        carrier = Carrier(
                            client_id=self.client_id,
                            carrier_id=f"{self.client_id}_{payer_id}_{carrier_name}",
                            carrier_name=carrier_name,
                            payer_id=payer_id
                        )
                        session.add(carrier)
                        count += 1

                logger.info(f"Loaded {count} new carriers")
                return count

        except Exception as e:
            logger.error(f"Error loading carriers: {e}")
            raise

    def load_denial_categories_from_claims(self):
        """
        Extract unique denial categories from claims

        Returns:
            Number of categories loaded
        """
        try:
            with self.db_manager.session_scope() as session:
                # Get unique denial categories
                categories = session.query(Claim.denial_category).distinct().all()

                count = 0
                for (category,) in categories:
                    if category:
                        # Check if category already exists
                        existing = session.query(DenialCategory).filter_by(
                            category_code=category
                        ).first()

                        if not existing:
                            denial_cat = DenialCategory(
                                category_code=category,
                                category_name=category,
                                category_description=f"Denial category: {category}"
                            )
                            session.add(denial_cat)
                            count += 1

                logger.info(f"Loaded {count} new denial categories")
                return count

        except Exception as e:
            logger.error(f"Error loading denial categories: {e}")
            raise

    def _parse_date(self, date_value):
        """
        Parse date value from various formats

        Args:
            date_value: Date value from Excel/CSV

        Returns:
            datetime.date object or None
        """
        if pd.isna(date_value):
            return None

        if isinstance(date_value, datetime):
            return date_value.date()

        if isinstance(date_value, str):
            try:
                return pd.to_datetime(date_value).date()
            except:
                return None

        return None

    def get_data_summary(self):
        """
        Get summary statistics of loaded data

        Returns:
            Dictionary with summary statistics
        """
        try:
            with self.db_manager.session_scope() as session:
                total_claims = session.query(Claim).count()
                total_carriers = session.query(Carrier).count()
                total_categories = session.query(DenialCategory).count()

                denied_claims = session.query(Claim).filter(
                    Claim.denial_status == 'DENIED'
                ).count()

                summary = {
                    'total_claims': total_claims,
                    'total_carriers': total_carriers,
                    'total_denial_categories': total_categories,
                    'denied_claims': denied_claims,
                    'denial_rate': denied_claims / total_claims if total_claims > 0 else 0
                }

                return summary

        except Exception as e:
            logger.error(f"Error getting data summary: {e}")
            raise


def load_initial_data(file_path=None, client_id: str = 'default'):
    """
    Load initial data from default dataset location

    Args:
        file_path: Optional path to data file
        client_id: Client identifier for data isolation

    Returns:
        Number of records loaded
    """
    loader = DataLoader(client_id=client_id)

    if file_path is None:
        file_path = DATA_DIR / 'dataset.xlsx'

    if not Path(file_path).exists():
        logger.error(f"Data file not found: {file_path}")
        raise FileNotFoundError(f"Data file not found: {file_path}")

    # Determine file type and load
    if str(file_path).endswith('.xlsx') or str(file_path).endswith('.xls'):
        count = loader.load_from_excel(file_path)
    elif str(file_path).endswith('.csv'):
        count = loader.load_from_csv(file_path)
    else:
        raise ValueError(f"Unsupported file format: {file_path}")

    # Load carriers and categories
    loader.load_carriers_from_claims()
    loader.load_denial_categories_from_claims()

    # Print summary
    summary = loader.get_data_summary()
    logger.info(f"Data loading complete. Summary: {summary}")

    return count
