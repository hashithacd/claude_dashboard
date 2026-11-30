import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))

# Need to import after path is set
from prediction.prediction_pipeline import PredictionPipeline

# Load pipeline
pipeline = PredictionPipeline()
pipeline.load_models()

print("Checking ensemble manager...")
print(f"Global classes: {pipeline.ensemble_manager.global_classes_}")

print("\nChecking individual cluster ensembles...")
for cluster_id, ensemble in pipeline.ensemble_manager.cluster_ensembles.items():
    print(f"\nCluster {cluster_id}:")
    print(f"  Classes: {ensemble.classes_}")
    print(f"  Number of classes: {len(ensemble.classes_)}")

# Check if we can map class ID 4 to a name
if pipeline.ensemble_manager.global_classes_ is not None:
    print(f"\n\nGlobal classes array: {pipeline.ensemble_manager.global_classes_}")
    if len(pipeline.ensemble_manager.global_classes_) > 4:
        print(f"Class ID 4 maps to: {pipeline.ensemble_manager.global_classes_[4]}")
