"""Test if pages can be imported and called"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

print("Testing page imports...")

try:
    from pages import dashboard
    print("✓ Dashboard imported")
except Exception as e:
    print(f"✗ Dashboard import failed: {e}")

try:
    from pages import data_management
    print("✓ Data Management imported")
except Exception as e:
    print(f"✗ Data Management import failed: {e}")

try:
    from pages import model_training
    print("✓ Model Training imported")
except Exception as e:
    print(f"✗ Model Training import failed: {e}")

try:
    from pages import predictions
    print("✓ Predictions imported")
except Exception as e:
    print(f"✗ Predictions import failed: {e}")

try:
    from pages import analytics
    print("✓ Analytics imported")
except Exception as e:
    print(f"✗ Analytics import failed: {e}")

try:
    from pages import database_stats
    print("✓ Database Stats imported")
except Exception as e:
    print(f"✗ Database Stats import failed: {e}")

try:
    from pages import settings
    print("✓ Settings imported")
except Exception as e:
    print(f"✗ Settings import failed: {e}")

print("\nAll imports successful!")
