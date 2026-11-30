# Healthcare Claims Denial Prediction System - Complete Data Flow Process

## 1. INPUT: Raw Claims Data

1.1. Accept input file (CSV or Excel format)
1.2. Validate file exists and is readable
1.3. Detect file format (.csv, .xlsx, .xls)
1.4. Read file into pandas DataFrame

## 2. LOAD: Import into Database

2.1. Initialize database connection
2.2. Create database tables if not exist
   2.2.1. claims table
   2.2.2. carriers table
   2.2.3. clusters table
   2.2.4. claim_predictions table
   2.2.5. model_metadata table
   2.2.6. denial_categories table

2.3. Apply column mapping
   2.3.1. Map case_id to claim_id
   2.3.2. Map client_key to subscriber_id
   2.3.3. Map insurance_name to carrier_name
   2.3.4. Map dos to service_date
   2.3.5. Map action to denial_category
   2.3.6. Map primary_dx to diagnosis_code
   2.3.7. Map patientState to subscriber_state
   2.3.8. Map doctor_profile to provider_id
   2.3.9. Map denial to denial_reason
   2.3.10. Map touchedCount to touch_count

2.4. Handle duplicate claim_ids
   2.4.1. Group by claim_id
   2.4.2. Add sequence number for duplicates
   2.4.3. Create unique claim_id (original_id_sequence)

2.5. Set default values for missing columns
   2.5.1. Add payer_id from carrier_name if missing
   2.5.2. Set procedure_code to 'UNKNOWN' if missing
   2.5.3. Set place_of_service to '11' if missing
   2.5.4. Set claim_amount to 0.0 if missing
   2.5.5. Set allowed_amount to 0.0 if missing
   2.5.6. Set paid_amount to 0.0 if missing
   2.5.7. Set subscriber_age to 35 if missing
   2.5.8. Set subscriber_gender to 'U' if missing
   2.5.9. Set service_duration to 1 if missing
   2.5.10. Set units to 1 if missing
   2.5.11. Set days_to_process to 0 if missing
   2.5.12. Copy service_date to submission_date if missing
   2.5.13. Copy service_date to processed_date if missing
   2.5.14. Set denial_status based on denial_category

2.6. Load claims into database
   2.6.1. Check if claim_id already exists
   2.6.2. Skip if duplicate, increment skipped counter
   2.6.3. Parse date fields (service_date, submission_date, processed_date)
   2.6.4. Convert data types
   2.6.5. Create Claim object
   2.6.6. Add to session
   2.6.7. Commit in batches of 1000 records
   2.6.8. Log progress every 1000 records

2.7. Extract and load unique carriers
   2.7.1. Query distinct carrier_name and payer_id from claims
   2.7.2. Check if carrier already exists
   2.7.3. Create Carrier object if new
   2.7.4. Add to session
   2.7.5. Commit carriers

2.8. Extract and load unique denial categories
   2.8.1. Query distinct denial_category from claims
   2.8.2. Check if category already exists
   2.8.3. Create DenialCategory object if new
   2.8.4. Add to session
   2.8.5. Commit categories

2.9. Return count of loaded records

## 3. PREPROCESS: Clean, Engineer Features, Encode, Normalize

### 3.1. Data Cleaning

3.1.1. Create copy of DataFrame
3.1.2. Remove duplicate records by claim_id
3.1.3. Log number of duplicates removed
3.1.4. Handle missing values in numerical columns
   3.1.4.1. For each numerical feature (claim_amount, allowed_amount, subscriber_age, service_duration, units, days_to_process)
   3.1.4.2. Calculate median value
   3.1.4.3. Fill missing values with median
3.1.5. Handle missing values in categorical columns
   3.1.5.1. For each categorical feature (subscriber_id, payer_id, carrier_name, provider_id, procedure_code, diagnosis_code, place_of_service, subscriber_gender, subscriber_state)
   3.1.5.2. Fill missing values with 'UNKNOWN'
3.1.6. Remove records with missing target (denial_category)
3.1.7. Remove records with empty target
3.1.8. Log final record count

### 3.2. Feature Engineering

3.2.1. Create date-based features
   3.2.1.1. Convert service_date to datetime
   3.2.1.2. Convert submission_date to datetime
   3.2.1.3. Calculate days_to_submission (submission_date - service_date)
   3.2.1.4. Extract service_month from service_date
   3.2.1.5. Extract service_day_of_week from service_date
   3.2.1.6. Extract service_quarter from service_date

3.2.2. Create amount-based features
   3.2.2.1. Calculate allowed_ratio (allowed_amount / claim_amount)
   3.2.2.2. Handle division by zero (set to 0 if claim_amount is 0)
   3.2.2.3. Calculate paid_ratio (paid_amount / claim_amount)
   3.2.2.4. Handle division by zero (set to 0 if claim_amount is 0)
   3.2.2.5. Calculate denied_amount (claim_amount - paid_amount)

3.2.3. Create complexity features
   3.2.3.1. Calculate claim_complexity (units * service_duration)
   3.2.3.2. Fill missing service_duration with 1

3.2.4. Create age group categories
   3.2.4.1. Create bins [0, 18, 35, 50, 65, 100]
   3.2.4.2. Create labels ['0-18', '19-35', '36-50', '51-65', '65+']
   3.2.4.3. Apply pd.cut to subscriber_age

3.2.5. Create claim amount categories
   3.2.5.1. Create bins [0, 100, 500, 1000, 5000, inf]
   3.2.5.2. Create labels ['very_low', 'low', 'medium', 'high', 'very_high']
   3.2.5.3. Apply pd.cut to claim_amount

3.2.6. Log feature engineering completion

### 3.3. Encode Categorical Features

3.3.1. Initialize LabelEncoders dictionary
3.3.2. For each categorical feature
   3.3.2.1. Get feature column from DataFrame
   3.3.2.2. Convert to string type
   3.3.2.3. If fit=True (training)
      3.3.2.3.1. Create new LabelEncoder
      3.3.2.3.2. Fit encoder on feature values
      3.3.2.3.3. Store encoder in dictionary
   3.3.2.4. If fit=False (inference)
      3.3.2.4.1. Get existing encoder from dictionary
      3.3.2.4.2. Handle unseen values by replacing with 'UNKNOWN'
   3.3.2.5. Transform feature values to numeric codes
   3.3.2.6. Create new column with '_encoded' suffix
   3.3.2.7. Add encoded column to DataFrame
3.3.3. Log encoding completion

### 3.4. Normalize Numerical Features

3.4.1. Get list of numerical features to normalize
3.4.2. Select columns present in DataFrame
3.4.3. If fit=True (training)
   3.4.3.1. Initialize StandardScaler
   3.4.3.2. Fit scaler on numerical features
   3.4.3.3. Store scaler
3.4.4. If fit=False (inference)
   3.4.4.1. Get existing scaler
3.4.5. Transform numerical features
3.4.6. Replace original columns with normalized values
3.4.7. Log normalization completion

### 3.5. Save Preprocessor

3.5.1. Create preprocessor state dictionary
   3.5.1.1. Add scaler
   3.5.1.2. Add label_encoders
   3.5.1.3. Add feature_stats
   3.5.1.4. Add config
3.5.2. Serialize to pickle file
3.5.3. Save to data/processed/preprocessor.pkl
3.5.4. Log save location

### 3.6. Generate Documentation

3.6.1. Create pipeline_id with timestamp
3.6.2. Collect statistics
   3.6.2.1. Total records
   3.6.2.2. Number of features
   3.6.2.3. Number of classes
   3.6.2.4. Missing data percentage
3.6.3. Document categorical features
   3.6.3.1. For each categorical feature
   3.6.3.2. Count unique values
   3.6.3.3. Identify most common value
   3.6.3.4. Calculate frequency
3.6.4. Document numerical features
   3.6.4.1. For each numerical feature
   3.6.4.2. Calculate mean
   3.6.4.3. Calculate std
   3.6.4.4. Calculate min
   3.6.4.5. Calculate max
3.6.5. List transformations applied
3.6.6. Save documentation as JSON
3.6.7. Save to data/processed/preprocessing_pipeline_TIMESTAMP_documentation.json

## 4. CLUSTER: Segment Carriers into Groups

### 4.1. Prepare Carrier Data

4.1.1. Query all claims from database
4.1.2. Group by carrier_name
4.1.3. Calculate aggregated statistics per carrier
   4.1.3.1. total_claims (count)
   4.1.3.2. avg_claim_amount (mean)
   4.1.3.3. total_denied_claims (count where denied)
   4.1.3.4. denial_rate (denied/total)
   4.1.3.5. avg_days_to_process (mean)
   4.1.3.6. unique_procedures (count distinct)
   4.1.3.7. unique_diagnoses (count distinct)
4.1.4. Create carrier features DataFrame

### 4.2. Feature Selection for Clustering

4.2.1. Select clustering features from config
   4.2.1.1. total_claims
   4.2.1.2. avg_claim_amount
   4.2.1.3. denial_rate
4.2.2. Extract feature matrix X
4.2.3. Normalize features using StandardScaler
   4.2.3.1. Fit scaler on X
   4.2.3.2. Transform X

### 4.3. Determine Optimal Number of Clusters

4.3.1. Set max_clusters from config (default: 10)
4.3.2. For k from 2 to max_clusters
   4.3.2.1. Initialize KMeans with k clusters
   4.3.2.2. Fit KMeans on normalized features
   4.3.2.3. Get cluster labels
   4.3.2.4. If more than 1 cluster
      4.3.2.4.1. Calculate silhouette score
      4.3.2.4.2. Store score
   4.3.2.5. Calculate inertia
   4.3.2.6. Store inertia
4.3.3. Find k with highest silhouette score
4.3.4. If max silhouette score < threshold
   4.3.4.1. Use elbow method on inertia
4.3.5. Set optimal k (default from config if neither method works)

### 4.4. Perform Clustering

4.4.1. Initialize KMeans with optimal k
4.4.2. Set random_state from config
4.4.3. Fit KMeans on normalized carrier features
4.4.4. Get cluster labels for each carrier
4.4.5. Assign cluster labels to carriers
4.4.6. Log number of carriers per cluster

### 4.5. Analyze Clusters

4.5.1. For each cluster
   4.5.1.1. Get carriers in cluster
   4.5.1.2. Calculate cluster statistics
      4.5.1.2.1. Count carriers
      4.5.1.2.2. Average claims per carrier
      4.5.1.2.3. Average denial rate
      4.5.1.2.4. Average claim amount
   4.5.1.3. Log cluster characteristics

### 4.6. Assign Claims to Clusters

4.6.1. Create carrier-to-cluster mapping dictionary
4.6.2. For each claim in training data
   4.6.2.1. Get carrier_name
   4.6.2.2. Look up cluster_id from mapping
   4.6.2.3. Assign cluster_id to claim
4.6.3. Add cluster_id column to training DataFrame

### 4.7. Save Clustering Model

4.7.1. Create clustering state dictionary
   4.7.1.1. Add trained model
   4.7.1.2. Add scaler
   4.7.1.3. Add carrier_to_cluster mapping
   4.7.1.4. Add cluster_stats
   4.7.1.5. Add n_clusters
4.7.2. Serialize to pickle file
4.7.3. Save to data/models/carrier_clustering.pkl
4.7.4. Log save location

## 5. EMBED: Learn Categorical Feature Representations

### 5.1. Prepare Embedding Data

5.1.1. Select categorical features for embedding
   5.1.1.1. subscriber_id
   5.1.1.2. payer_id
   5.1.1.3. carrier_name
   5.1.1.4. provider_id
   5.1.1.5. procedure_code
   5.1.1.6. diagnosis_code
   5.1.1.7. place_of_service
   5.1.1.8. subscriber_state
5.1.2. Get encoded values for each feature
5.1.3. Build vocabularies (unique values per feature)

### 5.2. Build Vocabulary

5.2.1. For each categorical feature
   5.2.1.1. Get unique encoded values
   5.2.1.2. Count frequency of each value
   5.2.1.3. Filter by minimum frequency threshold (default: 5)
   5.2.1.4. Keep top values up to max_vocab_size (default: 10000)
   5.2.1.5. Add special token for unknown values
   5.2.1.6. Create value-to-index mapping
   5.2.1.7. Store vocabulary

### 5.3. Create Embedding Network Architecture

5.3.1. For each categorical feature
   5.3.1.1. Get vocabulary size
   5.3.1.2. Calculate embedding dimension (default: 50)
   5.3.1.3. Create Input layer
   5.3.1.4. Create Embedding layer
   5.3.1.5. Create Flatten layer
   5.3.1.6. Store feature input and embedding

5.3.2. Concatenate all embeddings
   5.3.2.1. Merge flattened embeddings
   5.3.2.2. Create concatenated layer

5.3.3. Add dense layers
   5.3.3.1. Dense layer 128 units, ReLU activation
   5.3.3.2. Dropout layer (0.3)
   5.3.3.3. Dense layer 64 units, ReLU activation
   5.3.3.4. Dropout layer (0.3)

5.3.4. Add output layer
   5.3.4.1. Dense layer with n_classes units
   5.3.4.2. Softmax activation

5.3.5. Create Model
   5.3.5.1. Inputs: all feature inputs
   5.3.5.2. Outputs: prediction layer

### 5.4. Compile Model

5.4.1. Set optimizer to Adam
5.4.2. Set learning rate from config (default: 0.001)
5.4.3. Set loss to categorical_crossentropy
5.4.4. Set metrics to accuracy
5.4.5. Compile model

### 5.5. Prepare Training Data

5.5.1. Split data into train and validation
   5.5.1.1. Use validation_split from config (default: 0.2)
   5.5.1.2. Shuffle data with random_state

5.5.2. For each categorical feature
   5.5.2.1. Map encoded values to vocabulary indices
   5.5.2.2. Handle unknown values (map to special token)
   5.5.2.3. Create feature array

5.5.3. Prepare target variable
   5.5.3.1. Get denial_category encoded values
   5.5.3.2. Convert to categorical (one-hot encoding)

5.5.4. Create input dictionary
   5.5.4.1. Key: feature name
   5.5.4.2. Value: feature array

### 5.6. Train Embedding Network

5.6.1. Set batch_size from config (default: 256)
5.6.2. Set epochs from config (default: 50)
5.6.3. Set early_stopping_patience from config (default: 5)

5.6.4. Configure early stopping callback
   5.6.4.1. Monitor validation loss
   5.6.4.2. Set patience
   5.6.4.3. Restore best weights

5.6.5. Fit model
   5.6.5.1. Input: training features dictionary
   5.6.5.2. Output: training labels (one-hot)
   5.6.5.3. Validation split
   5.6.5.4. Batch size
   5.6.5.5. Epochs
   5.6.5.6. Callbacks: early stopping
   5.6.5.7. Verbose: show progress

5.6.6. Store training history
   5.6.6.1. Training loss per epoch
   5.6.6.2. Validation loss per epoch
   5.6.6.3. Training accuracy per epoch
   5.6.6.4. Validation accuracy per epoch

### 5.7. Extract Learned Embeddings

5.7.1. Create intermediate model for embeddings
   5.7.1.1. Input: original model inputs
   5.7.1.2. Output: concatenated embeddings layer

5.7.2. For each training sample
   5.7.2.1. Pass through embedding model
   5.7.2.2. Get embedding vector
   5.7.2.3. Store embedding

5.7.3. Create embeddings DataFrame
   5.7.3.1. Columns: embedding dimensions
   5.7.3.2. Index: sample indices

### 5.8. Save Embedding Network

5.8.1. Save full model
   5.8.1.1. Serialize to HDF5 format
   5.8.1.2. Save to data/models/embedding_network.h5

5.8.2. Save vocabularies
   5.8.2.1. Serialize to pickle
   5.8.2.2. Save to data/models/vocabularies.pkl

5.8.3. Save embeddings
   5.8.3.1. Serialize to pickle
   5.8.3.2. Save to data/processed/embeddings.pkl

5.8.4. Log save locations

## 6. TRAIN: Build Cluster-Specific Classifiers

### 6.1. Prepare Training Data by Cluster

6.1.1. For each cluster_id
   6.1.1.1. Filter claims belonging to cluster
   6.1.1.2. Extract features (encoded + numerical)
   6.1.1.3. Extract target (denial_category)
   6.1.1.4. Split into train and validation sets
      6.1.1.4.1. Use test_size from config (default: 0.2)
      6.1.1.4.2. Use random_state from config (default: 42)
      6.1.1.4.3. Stratify by target
   6.1.1.5. Store in dictionaries
      6.1.1.5.1. X_train_dict[cluster_id]
      6.1.1.5.2. X_val_dict[cluster_id]
      6.1.1.5.3. y_train_dict[cluster_id]
      6.1.1.5.4. y_val_dict[cluster_id]

### 6.2. Train Random Forest Classifier

6.2.1. For each cluster
   6.2.1.1. Get training data for cluster
   6.2.1.2. Initialize RandomForestClassifier
      6.2.1.2.1. n_estimators from config (default: 100)
      6.2.1.2.2. max_depth from config (default: 20)
      6.2.1.2.3. min_samples_split from config (default: 10)
      6.2.1.2.4. min_samples_leaf from config (default: 5)
      6.2.1.2.5. random_state from config (default: 42)
      6.2.1.2.6. n_jobs from config (default: -1)
   6.2.1.3. Fit model on training data
   6.2.1.4. Predict on validation data
   6.2.1.5. Calculate metrics
      6.2.1.5.1. Accuracy
      6.2.1.5.2. Precision (weighted)
      6.2.1.5.3. Recall (weighted)
      6.2.1.5.4. F1-score (weighted)
   6.2.1.6. Store model
   6.2.1.7. Store metrics
   6.2.1.8. Log cluster performance

### 6.3. Train Gradient Boosting Classifier

6.3.1. For each cluster
   6.3.1.1. Get training data for cluster
   6.3.1.2. Initialize GradientBoostingClassifier
      6.3.1.2.1. n_estimators from config (default: 100)
      6.3.1.2.2. learning_rate from config (default: 0.1)
      6.3.1.2.3. max_depth from config (default: 10)
      6.3.1.2.4. min_samples_split from config (default: 10)
      6.3.1.2.5. min_samples_leaf from config (default: 5)
      6.3.1.2.6. random_state from config (default: 42)
   6.3.1.3. Fit model on training data
   6.3.1.4. Predict on validation data
   6.3.1.5. Calculate metrics
      6.3.1.5.1. Accuracy
      6.3.1.5.2. Precision (weighted)
      6.3.1.5.3. Recall (weighted)
      6.3.1.5.4. F1-score (weighted)
   6.3.1.6. Store model
   6.3.1.7. Store metrics
   6.3.1.8. Log cluster performance

### 6.4. Train Neural Network Classifier

6.4.1. For each cluster
   6.4.1.1. Get training data for cluster
   6.4.1.2. Get number of features
   6.4.1.3. Get number of classes in cluster
   6.4.1.4. Build neural network architecture
      6.4.1.4.1. Input layer (n_features)
      6.4.1.4.2. Dense layer 128 units, ReLU activation
      6.4.1.4.3. Dropout layer (0.3)
      6.4.1.4.4. Dense layer 64 units, ReLU activation
      6.4.1.4.5. Dropout layer (0.3)
      6.4.1.4.6. Dense layer 32 units, ReLU activation
      6.4.1.4.7. Dropout layer (0.3)
      6.4.1.4.8. Output layer (n_classes), Softmax activation
   6.4.1.5. Compile model
      6.4.1.5.1. Optimizer: Adam with learning_rate from config (default: 0.001)
      6.4.1.5.2. Loss: sparse_categorical_crossentropy
      6.4.1.5.3. Metrics: accuracy
   6.4.1.6. Configure callbacks
      6.4.1.6.1. EarlyStopping (patience from config, default: 10)
      6.4.1.6.2. Monitor: val_loss
      6.4.1.6.3. Restore best weights
   6.4.1.7. Fit model
      6.4.1.7.1. Training data
      6.4.1.7.2. Training labels
      6.4.1.7.3. Validation data
      6.4.1.7.4. Batch size from config (default: 128)
      6.4.1.7.5. Epochs from config (default: 100)
      6.4.1.7.6. Callbacks
      6.4.1.7.7. Verbose: show progress
   6.4.1.8. Predict on validation data
   6.4.1.9. Calculate metrics
      6.4.1.9.1. Accuracy
      6.4.1.9.2. Precision (weighted)
      6.4.1.9.3. Recall (weighted)
      6.4.1.9.4. F1-score (weighted)
   6.4.1.10. Store model
   6.4.1.11. Store metrics
   6.4.1.12. Log cluster performance

### 6.5. Save Individual Models

6.5.1. For each model type (RF, GB, NN)
   6.5.1.1. For each cluster
      6.5.1.1.1. Serialize model
      6.5.1.1.2. Save to data/models/{model_type}_cluster_{cluster_id}.pkl
      6.5.1.1.3. Log save location

### 6.6. Save Model Metadata

6.6.1. For each cluster
   6.6.1.1. Create metadata dictionary
      6.6.1.1.1. cluster_id
      6.6.1.1.2. n_samples_train
      6.6.1.1.3. n_samples_val
      6.6.1.1.4. n_features
      6.6.1.1.5. n_classes
      6.6.1.1.6. model_types trained
      6.6.1.1.7. training_date
      6.6.1.1.8. config_used
   6.6.1.2. For each model
      6.6.1.2.1. Add validation metrics
      6.6.1.2.2. Add training time
6.6.2. Serialize metadata
6.6.3. Save to data/models/model_metadata.json

## 7. ENSEMBLE: Combine Models for Robust Predictions

### 7.1. Create Ensemble for Each Cluster

7.1.1. For each cluster_id
   7.1.1.1. Get list of trained models for cluster
      7.1.1.1.1. Random Forest model
      7.1.1.1.2. Gradient Boosting model
      7.1.1.1.3. Neural Network model
   7.1.1.2. Create ensemble model object
   7.1.1.3. Store models in ensemble
   7.1.1.4. Set ensemble method from config (default: 'stacking')

### 7.2. Configure Ensemble Method

7.2.1. If method = 'voting'
   7.2.1.1. Get voting_type from config (default: 'soft')
   7.2.1.2. Create VotingClassifier
      7.2.1.2.1. Estimators: list of (name, model) tuples
      7.2.1.2.2. Voting: soft or hard
      7.2.1.2.3. n_jobs: -1
   7.2.1.3. Set as ensemble_model

7.2.2. If method = 'stacking'
   7.2.2.1. Get meta_learner from config (default: 'logistic_regression')
   7.2.2.2. Create base estimators list
   7.2.2.3. Initialize meta-learner
      7.2.2.3.1. If logistic_regression: LogisticRegression(max_iter=1000)
      7.2.2.3.2. If random_forest: RandomForestClassifier(n_estimators=100)
      7.2.2.3.3. If gradient_boosting: GradientBoostingClassifier(n_estimators=100)
   7.2.2.4. Create StackingClassifier
      7.2.2.4.1. Estimators: base estimators
      7.2.2.4.2. Final estimator: meta-learner
      7.2.2.4.3. cv: 5
      7.2.2.4.4. n_jobs: -1
   7.2.2.5. Set as ensemble_model

7.2.3. If method = 'weighted'
   7.2.3.1. Get weights from config or calculate from validation performance
   7.2.3.2. If weights not provided
      7.2.3.2.1. For each model
      7.2.3.2.2. Get validation accuracy
      7.2.3.2.3. Use accuracy as weight
      7.2.3.2.4. Normalize weights to sum to 1
   7.2.3.3. Store weights dictionary
      7.2.3.3.1. Key: model name
      7.2.3.3.2. Value: weight

### 7.3. Fit Ensemble Models

7.3.1. For each cluster
   7.3.1.1. Get training data for cluster
   7.3.1.2. Get validation data for cluster
   7.3.1.3. Get ensemble for cluster
   7.3.1.4. If voting or stacking
      7.3.1.4.1. Fit ensemble_model on training data
      7.3.1.4.2. Predict on validation data
      7.3.1.4.3. Calculate ensemble metrics
   7.3.1.5. If weighted
      7.3.1.5.1. Already fitted during individual training
      7.3.1.5.2. Calculate weighted predictions on validation
         7.3.1.5.2.1. For each model
         7.3.1.5.2.2. Get model predictions (probabilities)
         7.3.1.5.2.3. Multiply by model weight
         7.3.1.5.2.4. Sum weighted probabilities
         7.3.1.5.2.5. Take argmax for final prediction
      7.3.1.5.3. Calculate ensemble metrics
   7.3.1.6. Store ensemble performance
   7.3.1.7. Log ensemble performance vs individual models

### 7.4. Save Ensemble Models

7.4.1. For each cluster
   7.4.1.1. Create ensemble state dictionary
      7.4.1.1.1. base_classifiers (dict of models)
      7.4.1.1.2. ensemble_model (if voting/stacking)
      7.4.1.1.3. method
      7.4.1.1.4. weights (if weighted)
      7.4.1.1.5. classes_ (unique class labels)
      7.4.1.1.6. n_features_in_
      7.4.1.1.7. feature_names_in_
   7.4.1.2. Serialize to pickle
   7.4.1.3. Save to data/models/ensemble_cluster_{cluster_id}.pkl
   7.4.1.4. Log save location

### 7.5. Create Ensemble Manager

7.5.1. Initialize ClusterEnsembleManager
7.5.2. Load all cluster ensembles
   7.5.2.1. For each cluster_id
   7.5.2.2. Load ensemble from file
   7.5.2.3. Add to ensemble_manager.cluster_ensembles dictionary
7.5.3. Build global_classes_ array
   7.5.3.1. Collect all unique classes from all ensembles
   7.5.3.2. Sort classes
   7.5.3.3. Store as numpy array
7.5.4. Store ensemble_manager

## 8. ANOMALY DETECTION: Build Anomaly Detector

### 8.1. Prepare Training Data for Anomaly Detection

8.1.1. Get all training features (after preprocessing)
8.1.2. Select numerical and encoded features
8.1.3. Convert to numpy array
8.1.4. Handle NaN and infinite values
   8.1.4.1. Replace inf with NaN
   8.1.4.2. Calculate statistics ignoring NaN

### 8.2. Fit Anomaly Detector

8.2.1. Initialize AnomalyDetector
   8.2.1.1. Set threshold from config (default: 0.05)
8.2.2. Calculate feature statistics
   8.2.2.1. Calculate mean per feature (nanmean)
   8.2.2.2. Calculate std per feature (nanstd)
   8.2.2.3. Calculate min per feature (nanmin)
   8.2.2.4. Calculate max per feature (nanmax)
8.2.3. Handle zero standard deviations
   8.2.3.1. Replace NaN std with 1.0
   8.2.3.2. Replace 0 std with 1.0
8.2.4. Store feature statistics
8.2.5. Store feature names if provided
8.2.6. Log anomaly detector fitted

### 8.3. Save Anomaly Detector

8.3.1. Create detector state dictionary
   8.3.1.1. feature_stats (mean, std, min, max)
   8.3.1.2. threshold
   8.3.1.3. feature_names
8.3.2. Serialize to pickle
8.3.3. Save to data/models/anomaly_detector.pkl
8.3.4. Log save location

## 9. PREDICT: Inference on New Claims

### 9.1. Load Prediction Pipeline

9.1.1. Initialize PredictionPipeline
9.1.2. Load preprocessor
   9.1.2.1. Load from data/processed/preprocessor.pkl
   9.1.2.2. Extract scaler
   9.1.2.3. Extract label_encoders
   9.1.2.4. Extract feature_stats
   9.1.2.5. Extract config
9.1.3. Load clusterer
   9.1.3.1. Load from data/models/carrier_clustering.pkl
   9.1.3.2. Extract model
   9.1.3.3. Extract scaler
   9.1.3.4. Extract carrier_to_cluster mapping
   9.1.3.5. Extract n_clusters
9.1.4. Load ensemble manager
   9.1.4.1. For each cluster (0 to n_clusters-1)
      9.1.4.1.1. Load ensemble from data/models/ensemble_cluster_{id}.pkl
      9.1.4.1.2. Add to cluster_ensembles dictionary
   9.1.4.2. Build global_classes_ array
9.1.5. Load anomaly detector
   9.1.5.1. Load from data/models/anomaly_detector.pkl
   9.1.5.2. Extract feature_stats
   9.1.5.3. Extract threshold
9.1.6. Build category mapping from database
   9.1.6.1. Query unique denial_category from claims
   9.1.6.2. Sort alphabetically
   9.1.6.3. Create index-to-category mapping dictionary
   9.1.6.4. Store as category_mapping
9.1.7. Set is_fitted = True
9.1.8. Log all models loaded successfully

### 9.2. Read New Claims Data

9.2.1. Read input file
   9.2.1.1. If CSV: use pd.read_csv
   9.2.1.2. If Excel: use pd.read_excel
9.2.2. Log number of claims loaded
9.2.3. Store original claim_ids

### 9.3. Apply Column Mapping

9.3.1. Check if column mapping needed
9.3.2. Create rename dictionary
   9.3.2.1. case_id → claim_id
   9.3.2.2. client_key → subscriber_id
   9.3.2.3. insurance_name → carrier_name
   9.3.2.4. dos → service_date
   9.3.2.5. action → denial_category
   9.3.2.6. primary_dx → diagnosis_code
   9.3.2.7. patientState → subscriber_state
   9.3.2.8. doctor_profile → provider_id
   9.3.2.9. denial → denial_reason
   9.3.2.10. touchedCount → touch_count
9.3.3. Rename columns
9.3.4. Add missing columns with default values
   9.3.4.1. payer_id from carrier_name
   9.3.4.2. procedure_code = 'UNKNOWN'
   9.3.4.3. place_of_service = '11'
   9.3.4.4. claim_amount = 0.0
   9.3.4.5. allowed_amount = 0.0
   9.3.4.6. paid_amount = 0.0
   9.3.4.7. subscriber_age = 35
   9.3.4.8. subscriber_gender = 'U'
   9.3.4.9. service_duration = 1
   9.3.4.10. units = 1
   9.3.4.11. days_to_process = 0
   9.3.4.12. submission_date from service_date
   9.3.4.13. processed_date from service_date
   9.3.4.14. denial_status = 'DENIED'
9.3.5. Log column mapping applied

### 9.4. Preprocess New Data

9.4.1. Clean data (same as step 3.1)
9.4.2. Engineer features (same as step 3.2)
9.4.3. Encode categorical features (fit=False, same as step 3.3)
9.4.4. Normalize numerical features (fit=False, same as step 3.4)
9.4.5. Log preprocessing complete

### 9.5. Assign Claims to Clusters

9.5.1. For each claim
   9.5.1.1. Get carrier_name
   9.5.1.2. Look up cluster_id from carrier_to_cluster mapping
   9.5.1.3. If carrier not in mapping
      9.5.1.3.1. Aggregate carrier features
      9.5.1.3.2. Normalize using cluster scaler
      9.5.1.3.3. Predict cluster using clustering model
   9.5.1.4. Assign cluster_id
9.5.2. Log cluster distribution
9.5.3. Store cluster_labels array

### 9.6. Prepare Features for Prediction

9.6.1. Select feature columns
   9.6.1.1. All columns ending with '_encoded'
   9.6.1.2. Original numerical features from config
   9.6.1.3. Engineered numerical features
      9.6.1.3.1. days_to_submission
      9.6.1.3.2. service_month
      9.6.1.3.3. service_day_of_week
      9.6.1.3.4. service_quarter
      9.6.1.3.5. allowed_ratio
      9.6.1.3.6. paid_ratio
      9.6.1.3.7. denied_amount
9.6.2. Extract feature matrix X
9.6.3. Log number of features selected
9.6.4. Verify feature count matches expected (22 features)

### 9.7. Detect Anomalies

9.7.1. Initialize anomaly arrays
   9.7.1.1. is_anomaly (boolean array)
   9.7.1.2. anomaly_scores (float array)
9.7.2. If anomaly detector available
   9.7.2.1. Get expected feature count
   9.7.2.2. Get actual feature count
   9.7.2.3. If dimensions match
      9.7.2.3.1. Calculate z-scores per feature
         9.7.2.3.1.1. z = |X - mean| / (std + 1e-8)
      9.7.2.3.2. Replace NaN z-scores with 0
      9.7.2.3.3. Calculate anomaly score = max z-score across features
      9.7.2.3.4. Mark as anomaly if score > (1.0 / threshold)
      9.7.2.3.5. Store is_anomaly and anomaly_scores
   9.7.2.4. If dimensions don't match
      9.7.2.4.1. Log warning
      9.7.2.4.2. Skip anomaly detection
      9.7.2.4.3. Return all zeros
9.7.3. Log number of anomalies detected

### 9.8. Make Predictions Using Ensemble

9.8.1. Initialize probability matrix (n_samples x n_global_classes)
9.8.2. For each cluster_id in ensemble_manager
   9.8.2.1. Create cluster mask (cluster_labels == cluster_id)
   9.8.2.2. If no samples in cluster, skip
   9.8.2.3. Extract features for cluster samples (X_cluster)
   9.8.2.4. Get ensemble for cluster
   9.8.2.5. Call ensemble.predict_proba(X_cluster)
   9.8.2.6. Get cluster's class labels
   9.8.2.7. Map cluster classes to global class indices
      9.8.2.7.1. For each cluster class
      9.8.2.7.2. Find index in global_classes_
      9.8.2.7.3. Create mapping array
   9.8.2.8. Assign cluster probabilities to correct global positions
      9.8.2.8.1. Use advanced indexing
      9.8.2.8.2. probabilities[cluster_mask_indices, global_indices] = cluster_proba
9.8.3. Get prediction indices (argmax of probabilities per sample)
9.8.4. Map indices to encoded class values
   9.8.4.1. predicted_ids = global_classes_[prediction_indices]
9.8.5. Calculate confidence scores
   9.8.5.1. confidence_scores = max probability per sample

### 9.9. Decode Predictions to Category Names

9.9.1. For each predicted_id
   9.9.1.1. Convert to integer
   9.9.1.2. Look up in category_mapping dictionary
   9.9.1.3. If found, get category name
   9.9.1.4. If not found, use 'UNKNOWN_{id}'
   9.9.1.5. Store in predicted_categories array
9.9.2. Log sample predictions (first 5)

### 9.10. Create Results DataFrame

9.10.1. Create DataFrame with columns
   9.10.1.1. claim_id (if available)
   9.10.1.2. predicted_category
   9.10.1.3. confidence_score
   9.10.1.4. cluster_id
   9.10.1.5. is_anomaly
   9.10.1.6. anomaly_score
9.10.2. If probability columns requested
   9.10.2.1. For each global class
      9.10.2.1.1. Get encoded class id
      9.10.2.1.2. Decode to category name using category_mapping
      9.10.2.1.3. Add column 'prob_{category_name}'
      9.10.2.1.4. Fill with probability values
9.10.3. Log predictions complete

## 10. OUTPUT: Denial Predictions with Confidence Scores

### 10.1. Display Results

10.1.1. Show sample predictions (first 10 rows)
10.1.2. Display as formatted table
10.1.3. Log to console

### 10.2. Calculate Summary Statistics

10.2.1. Total claims processed
10.2.2. Predicted denials count
   10.2.2.1. Count where predicted_category != 'PAID'
10.2.3. Predicted paid count
   10.2.3.1. Count where predicted_category == 'PAID'
10.2.4. Average confidence score
10.2.5. High confidence predictions count
   10.2.5.1. Count where confidence_score >= threshold (default: 0.7)
10.2.6. Low confidence predictions count
   10.2.6.1. Count where confidence_score < threshold
10.2.7. Anomalies detected count
10.2.8. Display summary statistics

### 10.3. Generate Category Distribution

10.3.1. Count predictions per category
10.3.2. Calculate percentage per category
10.3.3. Sort by count descending
10.3.4. Display distribution table
10.3.5. Log distribution

### 10.4. Save Results to File

10.4.1. If output file specified
   10.4.1.1. Determine file format (CSV or Excel)
   10.4.1.2. If CSV
      10.4.1.2.1. Convert DataFrame to CSV
      10.4.1.2.2. Save to output file path
   10.4.1.3. If Excel
      10.4.1.3.1. Create ExcelWriter
      10.4.1.3.2. Write DataFrame to 'Predictions' sheet
      10.4.1.3.3. Save Excel file
   10.4.1.4. Log file saved location
   10.4.1.5. Log number of records saved

### 10.5. Save Results to Database (Optional)

10.5.1. If save_to_db flag is True
   10.5.2. Open database session
   10.5.3. For each prediction row
      10.5.3.1. Get claim_id
      10.5.3.2. Get predicted_category
      10.5.3.3. Get confidence_score
      10.5.3.4. Get cluster_id
      10.5.3.5. Get is_anomaly
      10.5.3.6. Get anomaly_score
      10.5.3.7. Create ClaimPrediction object
         10.5.3.7.1. claim_id
         10.5.3.7.2. predicted_category
         10.5.3.7.3. confidence_score
         10.5.3.7.4. cluster_id
         10.5.3.7.5. is_anomaly
         10.5.3.7.6. anomaly_score
         10.5.3.7.7. prediction_date (current timestamp)
         10.5.3.7.8. model_version
      10.5.3.8. Add to session
      10.5.3.9. Commit in batches of 1000
   10.5.4. Final commit
   10.5.5. Close session
   10.5.6. Log number of predictions saved to database

### 10.6. Generate Prediction Report

10.6.1. Create report sections
   10.6.1.1. Prediction summary
   10.6.1.2. Category distribution
   10.6.1.3. Confidence distribution
   10.6.1.4. Anomaly summary
   10.6.1.5. Cluster distribution
10.6.2. Format report as text or HTML
10.6.3. Save report to file (optional)
10.6.4. Display report

### 10.7. Return Results

10.7.1. Return results DataFrame
10.7.2. Return summary statistics dictionary
10.7.3. Log completion message
10.7.4. Log total processing time
