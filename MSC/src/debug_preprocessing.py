import pandas as pd
import pickle
from preprocessing.data_preprocessing import DataPreprocessor

# Load preprocessor
preprocessor = DataPreprocessor()
prep_state = pickle.load(open('data/processed/preprocessor.pkl', 'rb'))
preprocessor.scaler = prep_state['scaler']
preprocessor.label_encoders = prep_state['label_encoders']
preprocessor.feature_stats = prep_state['feature_stats']
preprocessor.config = prep_state['config']

# Load and transform data
df = pd.read_csv('new_claims.csv')
print(f"Original columns ({len(df.columns)}): {list(df.columns)}\n")

# Apply column mapping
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

rename_dict = {old: new for old, new in column_mapping.items() if old in df.columns}
df.rename(columns=rename_dict, inplace=True)

# Add missing columns
if 'payer_id' not in df.columns and 'carrier_name' in df.columns:
    df['payer_id'] = df['carrier_name']
if 'procedure_code' not in df.columns:
    df['procedure_code'] = 'UNKNOWN'
if 'place_of_service' not in df.columns:
    df['place_of_service'] = '11'
if 'claim_amount' not in df.columns:
    df['claim_amount'] = 0.0
if 'allowed_amount' not in df.columns:
    df['allowed_amount'] = 0.0  # Changed from None to 0.0
if 'paid_amount' not in df.columns:
    df['paid_amount'] = 0.0  # Changed from None to 0.0
if 'subscriber_age' not in df.columns:
    df['subscriber_age'] = 30  # Changed from None to 30
if 'subscriber_gender' not in df.columns:
    df['subscriber_gender'] = 'M'
if 'service_duration' not in df.columns:
    df['service_duration'] = 1  # Changed from None to 1
if 'units' not in df.columns:
    df['units'] = 1
if 'days_to_process' not in df.columns:
    df['days_to_process'] = 0  # Changed from None to 0
if 'submission_date' not in df.columns and 'service_date' in df.columns:
    df['submission_date'] = df['service_date']
if 'processed_date' not in df.columns and 'service_date' in df.columns:
    df['processed_date'] = df['service_date']
if 'denial_status' not in df.columns:
    df['denial_status'] = 'DENIED'

print(f"After column mapping ({len(df.columns)}):\n")

# Clean data
df = preprocessor.clean_data(df)
print(f"\nAfter cleaning ({len(df.columns)}): {list(df.columns)}\n")

# Engineer features
df = preprocessor.engineer_features(df)
print(f"\nAfter engineering ({len(df.columns)}): {list(df.columns)}\n")

# Encode categorical
df = preprocessor.encode_categorical_features(df, fit=False)
print(f"\nAfter encoding ({len(df.columns)}):")
for col in sorted(df.columns):
    print(f"  - {col}")

# Normalize numerical
df = preprocessor.normalize_numerical_features(df, fit=False)
print(f"\nAfter normalization ({len(df.columns)}):")
for col in sorted(df.columns):
    print(f"  - {col}")

# Select features
feature_cols = [col for col in df.columns
               if col.endswith('_encoded') or
               col in preprocessor.config['numerical_features']]

print(f"\n{'='*80}")
print(f"Final feature selection ({len(feature_cols)}):")
for i, col in enumerate(sorted(feature_cols), 1):
    print(f"  {i}. {col}")

print(f"\n{'='*80}")
print(f"Expected by model: 22")
print(f"Actually got: {len(feature_cols)}")
print(f"Mismatch: {22 - len(feature_cols)} features")
