import pickle
import numpy as np

# Load one of the ensemble models
with open('data/models/ensemble_cluster_0.pkl', 'rb') as f:
    ensemble = pickle.load(f)

print("Ensemble type:", type(ensemble))
print("Ensemble attributes:", dir(ensemble))

# Get the first classifier
if hasattr(ensemble, 'classifiers'):
    clf = ensemble.classifiers[0]
    print("\nFirst classifier type:", type(clf))

    if hasattr(clf, 'imputer'):
        imputer = clf.imputer
        print("\nImputer n_features_in_:", imputer.n_features_in_)
        if hasattr(imputer, 'feature_names_in_'):
            print("\nFeatures expected by model:")
            for i, feat in enumerate(imputer.feature_names_in_, 1):
                print(f"  {i}. {feat}")
        else:
            print("Feature names not available in imputer")

    if hasattr(clf, 'model'):
        model = clf.model
        print("\nModel type:", type(model))
        if hasattr(model, 'n_features_in_'):
            print("Model n_features_in_:", model.n_features_in_)
        if hasattr(model, 'feature_names_in_'):
            print("\nModel feature names:")
            for i, feat in enumerate(model.feature_names_in_, 1):
                print(f"  {i}. {feat}")
