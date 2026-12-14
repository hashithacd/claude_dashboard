# Healthcare Claims Denial Prediction System

A comprehensive machine learning framework for enhanced denial category prediction in US healthcare claims processing using advanced predictive analytics, claims embedding networks, and cluster-specific ensemble models.

## Overview

This system addresses the critical challenge of healthcare claims denial management by combining:
- **Advanced Feature Embedding**: Neural network-based embedding for categorical features
- **Carrier-Specific Clustering**: Unsupervised segmentation of carriers into groups with similar denial patterns
- **Multi-Model Ensemble**: Cluster-specific classification models with ensemble integration
- **Anomaly Detection**: Identification of unusual claim patterns
- **Proactive Management**: Transform reactive denial management into proactive risk mitigation

## Architecture

The system follows the architecture described in the research proposal:

```
Data Sources → Preprocessing → Embedding Network → Clustering →
Classification → Ensemble → Prediction Pipeline
```

### Key Components

1. **Data Layer** (`database/`)
   - SQLAlchemy ORM models
   - Support for SQLite, PostgreSQL, MySQL
   - Claims, predictions, carriers, and cluster information

2. **Preprocessing** (`preprocessing/`)
   - Data cleaning and validation
   - Feature engineering
   - Categorical encoding
   - Numerical normalization
   - Preprocessing documentation

3. **Embedding Network** (`embedding/`)
   - Categorical feature selection
   - Vocabulary building
   - Neural network-based embedding learning
   - Feature representation extraction

4. **Clustering** (`models/clustering/`)
   - Carrier-specific segmentation
   - K-means, hierarchical, DBSCAN support
   - Optimal cluster selection
   - Cluster visualization

5. **Classification** (`models/classification/`)
   - Random Forest, Gradient Boosting, Neural Network
   - Cluster-specific model training
   - Ensemble methods (voting, stacking, weighted)

6. **Prediction Pipeline** (`prediction/`)
   - Complete inference workflow
   - Anomaly detection
   - Batch and single prediction
   - Confidence scoring

## Quick start (fresh clone)

```bash
cd src
python -m venv .venv
.venv\Scripts\activate          # Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
```

1. Put your claims into `data/input/claims_input.csv`. The header row is already there; add one row per claim. Required columns: `claim_id, subscriber_id, payer_id, carrier_name, provider_id, procedure_code, diagnosis_code, claim_amount, service_date, submission_date, denial_status`. Optional columns: `allowed_amount, paid_amount, processed_date, place_of_service, subscriber_gender, subscriber_age, subscriber_state, service_duration, units, days_to_process, denial_category, denial_reason`.
Instead of the template you can drop the raw extract (`.xlsx` or `.csv`) into `data/input/` with its own column names; they are mapped on load. See the README in the project folder for the details.

2. Run:

```bash
python run.py check     # packages and input file
python run.py load      # load the input file into the local database
python run.py kg        # knowledge-graph evaluations (the final method)
python run.py train     # train the earlier carrier-clustered models
python run.py test      # unit tests of the knowledge-graph package
python run.py app       # open the Streamlit app
python run.py all       # check, load, kg and train
```

Use `--client-id <name>` to keep several data sets apart. The database, models and results are created under `data/` on first run and are not part of the repository.

## Installation

### Prerequisites

- Python 3.8 or higher
- pip package manager

### Setup

1. Clone or download the project:
```bash
cd MSC/src
```

2. Create virtual environment:
```bash
python -m venv .venv
```

3. Activate virtual environment:

**Windows:**
```bash
.venv\Scripts\activate
```

**Linux/Mac:**
```bash
source .venv/bin/activate
```

4. Install dependencies:
```bash
pip install -r requirements.txt
```

5. Create necessary directories (automatically created on first run):
```
data/
  ├── raw/
  ├── processed/
  └── models/
logs/
```

## Usage

### 1. Initialize Database and Load Data

```bash
python app.py init-db --data-file data/dataset.xlsx
```

This will:
- Create database tables
- Load claims data from Excel/CSV
- Extract carriers and denial categories

### 2. Train Models

```bash
python app.py train --data-file data/dataset.xlsx
```

Or if data is already loaded:
```bash
python app.py train --skip-data-load
```

Training pipeline includes:
1. Data preprocessing
2. Carrier clustering
3. Embedding network training
4. Cluster-specific classifier training
5. Ensemble model creation
6. Anomaly detector training
7. Model evaluation

### 3. Make Predictions

```bash
# Predict from file
python app.py predict --input new_claims.csv --output predictions.csv

# Save predictions to database
python app.py predict --input new_claims.csv --output predictions.csv --save-db
```

### 4. View Statistics

```bash
python app.py stats
```

## Data Format

### Input Data (Training)

CSV or Excel file with the following columns:

**Required:**
- `claim_id`: Unique claim identifier
- `subscriber_id`: Subscriber identifier
- `payer_id`: Payer identifier
- `carrier_name`: Insurance carrier name
- `provider_id`: Healthcare provider identifier
- `procedure_code`: Medical procedure code
- `diagnosis_code`: Diagnosis code
- `claim_amount`: Claim amount
- `service_date`: Date of service
- `submission_date`: Date claim was submitted
- `denial_category`: Target variable (for training)

**Optional:**
- `place_of_service`: Service location
- `subscriber_gender`: Patient gender
- `subscriber_age`: Patient age
- `subscriber_state`: Patient state
- `service_duration`: Duration of service
- `units`: Number of units
- `allowed_amount`: Allowed amount
- `paid_amount`: Amount paid
- `denial_status`: Denial status (DENIED, PAID, PENDING)
- `denial_reason`: Reason for denial

### Output Data (Predictions)

CSV/Excel with:
- `claim_id`: Original claim ID
- `predicted_category`: Predicted denial category
- `confidence_score`: Prediction confidence (0-1)
- `cluster_id`: Assigned carrier cluster
- `is_anomaly`: Anomaly flag
- `anomaly_score`: Anomaly score
- `prob_<category>`: Probability for each category

## Configuration

Edit `config/config.py` to customize:

- **Database**: Connection settings
- **Preprocessing**: Feature lists, train/test split
- **Embedding**: Dimensions, epochs, learning rate
- **Clustering**: Algorithm, number of clusters
- **Classification**: Model types, hyperparameters
- **Ensemble**: Method (voting/stacking/weighted)
- **Prediction**: Confidence threshold, anomaly detection

## Project Structure

```
src/
├── app.py                      # Main CLI application
├── train.py                    # Training script
├── requirements.txt            # Python dependencies
├── README.md                   # This file
│
├── config/                     # Configuration
│   ├── __init__.py
│   └── config.py              # All configuration settings
│
├── database/                   # Database layer
│   ├── __init__.py
│   ├── models.py              # SQLAlchemy models
│   ├── database.py            # Database manager
│   └── data_loader.py         # Data loading utilities
│
├── preprocessing/              # Data preprocessing
│   ├── __init__.py
│   ├── data_preprocessing.py  # Preprocessing pipeline
│   └── documentation.py       # Preprocessing documentation
│
├── embedding/                  # Embedding network
│   ├── __init__.py
│   └── embedding_network.py   # Neural embedding implementation
│
├── models/                     # ML models
│   ├── clustering/
│   │   ├── __init__.py
│   │   └── carrier_clustering.py
│   └── classification/
│       ├── __init__.py
│       ├── denial_classifier.py
│       └── ensemble_model.py
│
├── prediction/                 # Prediction pipeline
│   ├── __init__.py
│   └── prediction_pipeline.py
│
├── utils/                      # Utilities
│   ├── __init__.py
│   ├── logger.py              # Logging utilities
│   └── metrics.py             # Evaluation metrics
│
└── data/                       # Data directory
    ├── dataset.xlsx           # Input dataset
    ├── raw/                   # Raw data
    ├── processed/             # Processed data
    ├── models/                # Saved models
    └── claims_database.db     # SQLite database
```

## Key Features

### 1. Carrier-Specific Modeling
- Segments carriers into clusters with similar characteristics
- Trains specialized models for each cluster
- Improves prediction accuracy by accounting for carrier heterogeneity

### 2. Advanced Feature Engineering
- Automatic feature derivation from raw claims data
- Embedding-based representation for categorical features
- Temporal features (days to submission, seasonality)
- Financial features (ratios, amounts)

### 3. Ensemble Learning
- Combines multiple model types (RF, GBM, NN)
- Multiple ensemble strategies (voting, stacking, weighted)
- Improved robustness and accuracy

### 4. Anomaly Detection
- Identifies unusual claim patterns
- Helps detect potential fraud or data quality issues
- Statistical approach using feature distributions

### 5. Comprehensive Evaluation
- Per-cluster performance metrics
- Per-class precision, recall, F1-score
- Confusion matrices
- Financial impact metrics

## Expected Performance

Based on the research objectives:
- **Improved Accuracy**: 20%+ improvement over baseline methods
- **Reduced Financial Loss**: Potential recovery of millions in denied claims
- **Enhanced Efficiency**: Automated risk identification
- **Proactive Management**: Early warning for denial risks

## Logging and Monitoring

All operations are logged to:
- Console output
- `logs/application.log`
- Operation-specific logs (training.log, predict.log)

## Model Artifacts

Trained models are saved to `data/models/`:
- `preprocessor.pkl`: Preprocessing pipeline
- `vocabularies.pkl`: Feature vocabularies
- `embedding_network.h5`: Embedding model
- `carrier_clustering.pkl`: Clustering model
- `<model_type>_cluster_<id>.pkl`: Classification models
- `ensemble_cluster_<id>.pkl`: Ensemble models
- `anomaly_detector.pkl`: Anomaly detector

## Troubleshooting

### Common Issues

1. **Import Errors**: Ensure all dependencies are installed
   ```bash
   pip install -r requirements.txt
   ```

2. **Database Errors**: Check database configuration in `config/config.py`

3. **Memory Issues**: Reduce batch size in configuration

4. **Model Not Found**: Run training before prediction

## Future Enhancements

- Real-time prediction API
- Integration with EHR systems
- Automated claim correction suggestions
- Expansion to underpayment prediction
- Dashboard for monitoring

## Research Context

This implementation is based on the research proposal:
**"Leveraging Machine Learning and Data Mining Approach for Enhanced Denial Category Prediction in US Healthcare Claims Processing"**

By: Dasanayaka D.G.B.M.H.C.
University of Moratuwa, Sri Lanka

## License

Academic/Research Use

## Contact

For questions or issues, please refer to the research documentation or contact the development team.
