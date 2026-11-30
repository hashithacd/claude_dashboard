import pickle
import numpy as np

# Load one ensemble model to check its classes
print("Loading ensemble model for cluster 1...")
with open('data/models/ensemble_cluster_1.pkl', 'rb') as f:
    ensemble = pickle.load(f)

print(f"\nEnsemble type: {type(ensemble)}")
print(f"Ensemble classes_: {ensemble.classes_}")
print(f"Number of classes: {len(ensemble.classes_)}")

# Check if classes are numeric or strings
print(f"\nType of first class: {type(ensemble.classes_[0])}")

# If numeric, we need to build a mapping
if isinstance(ensemble.classes_[0], (int, np.integer)):
    print("\nClasses are NUMERIC IDs. Need to map to actual category names.")

    # Get all unique categories from database
    import sqlite3
    conn = sqlite3.connect('data/claims_database.db')
    cursor = conn.cursor()

    # Get unique denial categories
    cursor.execute('SELECT DISTINCT denial_category FROM claims WHERE denial_category IS NOT NULL ORDER BY denial_category')
    categories = [row[0] for row in cursor.fetchall()]

    print(f"\nCategories from database ({len(categories)}):")
    for i, cat in enumerate(categories):
        print(f"  {i}: {cat}")

    conn.close()

    # Check which numeric ID maps to which category
    print(f"\nModel's numeric classes: {sorted(ensemble.classes_)}")

else:
    print("\nClasses are STRINGS. No mapping needed.")
    print("Actual category names:")
    for i, cat in enumerate(ensemble.classes_):
        print(f"  {i}: {cat}")
