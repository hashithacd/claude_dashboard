import pandas as pd
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from app import apply_column_mapping
from prediction import PredictionPipeline

# Load data
df = pd.read_csv('new_claims.csv')
print(f"Original columns ({len(df.columns)}): {list(df.columns)}")

# Apply column mapping
df = apply_column_mapping(df)
print(f"\nAfter column mapping ({len(df.columns)}): {list(df.columns)}")

# Load pipeline
pipeline = PredictionPipeline()
pipeline.load_models()

# Preprocess
print("\n" + "="*80)
print("Starting preprocessing...")
print("="*80)

df_processed = pipeline.preprocess_new_data(df)
print(f"\nAfter preprocessing ({len(df_processed.columns)}): {list(df_processed.columns)}")

# Check which features are selected
feature_cols = [col for col in df_processed.columns
               if col.endswith('_encoded') or
               col in pipeline.preprocessor.config['numerical_features']]

print(f"\nFeature columns selected ({len(feature_cols)}):")
for i, col in enumerate(feature_cols, 1):
    print(f"  {i}. {col}")

print(f"\nTotal features for model: {len(feature_cols)}")
print(f"Expected by model: 22")
print(f"Mismatch: {22 - len(feature_cols)} features missing")

# Check what numerical features exist after engineering
numerical_in_df = [col for col in df_processed.columns if col in pipeline.preprocessor.config['numerical_features'] or col.replace('_normalized', '') in ['days_to_submission', 'service_month', 'service_day_of_week', 'service_quarter', 'allowed_ratio', 'paid_ratio', 'denied_amount', 'claim_complexity']]

print(f"\nNumerical features in dataframe:")
for col in df_processed.columns:
    if not col.endswith('_encoded') and col != 'claim_id':
        print(f"  - {col}")
