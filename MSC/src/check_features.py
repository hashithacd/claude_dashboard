import pickle
import pandas as pd

# Load preprocessor
prep = pickle.load(open('data/processed/preprocessor.pkl', 'rb'))

# Check label encoders
encoders = prep['label_encoders']
print("Label encoders:")
for key in encoders.keys():
    if key != 'target':
        print(f"  - {key}")

print(f"\nTotal categorical features: {len([k for k in encoders.keys() if k != 'target'])}")

# Check scaler features
scaler = prep['scaler']
print(f"\nNumerical features expected by scaler:")
for feat in scaler.feature_names_in_:
    print(f"  - {feat}")

print(f"\nTotal numerical features: {len(scaler.feature_names_in_)}")

# Total features = categorical + numerical
total_categorical = len([k for k in encoders.keys() if k != 'target'])
total_numerical = len(scaler.feature_names_in_)
print(f"\nTotal features expected: {total_categorical} + {total_numerical} = {total_categorical + total_numerical}")

# Now check a sample prediction data
print("\n" + "="*80)
print("Checking new_claims.csv after column mapping...")
print("="*80)

df = pd.read_csv('new_claims.csv')
print(f"\nOriginal columns ({len(df.columns)}):")
for col in df.columns:
    print(f"  - {col}")

# Apply column mapping (copy from app.py)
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
    df['allowed_amount'] = None
if 'paid_amount' not in df.columns:
    df['paid_amount'] = None
if 'subscriber_age' not in df.columns:
    df['subscriber_age'] = None
if 'subscriber_gender' not in df.columns:
    df['subscriber_gender'] = None
if 'service_duration' not in df.columns:
    df['service_duration'] = None
if 'units' not in df.columns:
    df['units'] = 1
if 'days_to_process' not in df.columns:
    df['days_to_process'] = None
if 'submission_date' not in df.columns and 'service_date' in df.columns:
    df['submission_date'] = df['service_date']
if 'processed_date' not in df.columns and 'service_date' in df.columns:
    df['processed_date'] = df['service_date']
if 'denial_status' not in df.columns:
    df['denial_status'] = 'DENIED'

print(f"\nAfter column mapping ({len(df.columns)}):")
for col in df.columns:
    print(f"  - {col}")

# Check which categorical features are present
print(f"\nCategorical features present:")
for encoder_key in encoders.keys():
    if encoder_key != 'target':
        present = "YES" if encoder_key in df.columns else "NO"
        print(f"  - {encoder_key}: {present}")

print(f"\nNumerical features present:")
for feat in scaler.feature_names_in_:
    present = "YES" if feat in df.columns else "NO"
    print(f"  - {feat}: {present}")
