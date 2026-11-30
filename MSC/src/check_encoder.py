import pickle

# Load preprocessor
prep = pickle.load(open('data/processed/preprocessor.pkl', 'rb'))

# Check label encoders
encoders = prep['label_encoders']
print("Available label encoders:")
for key in encoders.keys():
    print(f"  - {key}")

# Check if 'target' encoder exists
if 'target' in encoders:
    target_encoder = encoders['target']
    print(f"\nTarget encoder found!")
    print(f"Number of classes: {len(target_encoder.classes_)}")
    print(f"\nClass mapping:")
    for i, class_name in enumerate(target_encoder.classes_):
        print(f"  {i} -> {class_name}")
else:
    print("\n*** WARNING: 'target' encoder NOT found! ***")
    print("\nThis means the category names cannot be decoded.")
    print("The preprocessor might have saved the encoder with a different key.")

    # Check what the actual target column name is
    if 'denial_category' in encoders:
        print("\n'denial_category' encoder found instead!")
        encoder = encoders['denial_category']
        print(f"Number of classes: {len(encoder.classes_)}")
        print(f"\nClass mapping:")
        for i, class_name in enumerate(encoder.classes_):
            print(f"  {i} -> {class_name}")
