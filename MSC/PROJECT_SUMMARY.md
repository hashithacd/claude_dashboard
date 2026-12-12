# Healthcare Claims Denial Prediction System — Project Summary

## Overview

A comprehensive ML framework for predicting denial categories in US healthcare claims processing. Built as the research project for **Dasanayaka D.G.B.M.H.C.**, University of Moratuwa, Sri Lanka (CS5902 Research Seminar).

The system transforms reactive denial management into **proactive risk mitigation** — predicting claim denial categories before or at submission time, and enabling multiple hospitals to collaboratively train models without sharing raw patient data.

---

## Research Problem

| Problem | Scale |
|---|---|
| 65% of denied claims go unaddressed | ~3% net revenue loss |
| $25 average cost per claim rework | Billions lost industry-wide |
| Rare denial categories invisible to small clients | Poor recall, high manual effort |
| HIPAA prevents inter-hospital data sharing | No collaborative learning possible |

---

## Solution Architecture

### Core ML Pipeline

```
Data Sources (SQL / CSV)
        │
        ▼
Preprocessing ──────────────────────────────────────────────────┐
  Clean → Engineer 30+ features → Encode → Normalize            │
        │                                                        │
        ▼                                                        ▼
Embedding Network (Step 3.5)                          Clinical NLP (Step 3.6, optional)
  Vocab → Lookup → Dense(256→128→64)                    DenialReasonEncoder
  → 64-dim embedding vectors                             → 64-dim text vectors
        │                                                        │
        └───────────────── np.hstack ────────────────────────────┘
                                │
                          X_aug (features)
                                │
               ┌────────────────┴────────────────┐
               ▼                                 ▼
     K-means Carrier Clustering         Soft MoE (optional alt.)
     → cluster_id per claim             → learned soft routing
               │
               ▼
     Cluster-Specific Classifiers
     (XGBoost / LightGBM / Neural Network)
               │
               ▼
     Ensemble (Voting / Stacking / Weighted)
               │
               ▼
     Prediction Output
     + Conformal Sets (optional)
     + Anomaly Detection
```

### Federated Learning Layer

```
Hospital A ──local_round──► ΔW_A ──►┐
Hospital B ──local_round──► ΔW_B ──►├──► FedAvg Server ──► W_global
Hospital C ──local_round──► ΔW_C ──►┘         │
                                               ▼
                                    Distribute to all clients
                                    (dense trunk only — no raw PHI shared)
```

### Novel Contributions

| # | Contribution | What it does |
|---|---|---|
| 1 | **Embedding Integration Fix** | 64-dim vectors from embedding network fed into classifiers (was disconnected) |
| 2 | **Multi-Client Architecture** | Full data + model isolation per `client_id`; one deployment serves N hospitals |
| 3 | **Federated Learning (FedProx)** | Shared embedding trunk trained across hospitals without sharing PHI |
| 4 | **Supervised Contrastive Embeddings** | SupConLoss structures embedding space by denial category (Khosla et al., 2020) |
| 5 | **Clinical NLP on denial_reason** | ClinicalBERT/TF-IDF encodes previously unused text field into 64-dim features |
| 6 | **Conformal Prediction Sets** | Distribution-free sets with formal P(y_true ∈ C(x)) ≥ 1−α guarantee |
| 7 | **Soft Mixture of Experts** | Learned gating network replaces hard K-means routing; EM-trained XGBoost experts |

---

## Technology Stack

| Layer | Technologies |
|---|---|
| Language | Python 3.8+ |
| ML / Deep Learning | scikit-learn, TensorFlow/Keras, XGBoost, LightGBM |
| NLP (optional) | transformers (HuggingFace), PyTorch — ClinicalBERT / BioBERT |
| GPU Acceleration | CUDA — XGBoost `tree_method='hist'`, cuPy, cuML |
| Database / ORM | SQLAlchemy — SQLite (dev), PostgreSQL / MySQL (prod) |
| Data Processing | pandas, numpy, openpyxl, xlrd |
| Visualization | Plotly (interactive), matplotlib, seaborn (static) |
| Web Interface | Streamlit (9-page dashboard) |
| Model Serialization | pickle, joblib, Keras `.h5` / `.keras` |
| Code Quality | pytest, black, flake8, tqdm |

---

## Project Structure

```
MSC/
├── architecture.PNG
├── PROJECT_SUMMARY.md
├── flow-chart-Page-2.pdf
└── src/
    ├── app.py                          # Main CLI (8 subcommands)
    ├── train.py                        # Full training pipeline
    ├── streamlit_app.py                # 9-page Streamlit dashboard
    ├── quick_start.py
    ├── generate_synthetic_claims.py    # Realistic multi-client synthetic claims generator
    ├── requirements.txt
    │
    ├── config/
    │   └── config.py                   # 8 config dicts + get_client_paths()
    │
    ├── database/
    │   ├── models.py                   # 6 SQLAlchemy tables (all multi-client)
    │   ├── database.py                 # Connection + session management
    │   └── data_loader.py              # Excel/CSV ingestion + column mapping
    │
    ├── preprocessing/
    │   ├── data_preprocessing.py       # Feature engineering, encoding, normalization
    │   └── documentation.py            # Data quality reporting
    │
    ├── embedding/
    │   ├── embedding_network.py        # Standard Keras embedding + FL trunk methods
    │   ├── contrastive.py              # SupConLoss + ContrastiveEmbeddingPipeline
    │   └── text_embedding.py           # DenialReasonEncoder (ClinicalBERT / TF-IDF)
    │
    ├── models/
    │   ├── clustering/
    │   │   └── carrier_clustering.py   # K-means / Hierarchical / DBSCAN
    │   ├── classification/
    │   │   ├── denial_classifier.py    # XGBoost, LightGBM, Neural Network
    │   │   └── ensemble_model.py       # Voting / Stacking / Weighted ensembles
    │   └── mixture_of_experts.py       # GatingNetwork + SoftMixtureOfExperts
    │
    ├── federation/
    │   ├── __init__.py                 # Public API
    │   ├── server.py                   # FederationServer (FedAvg aggregation)
    │   ├── client.py                   # local_training_round() (FedProx)
    │   ├── utils.py                    # Weight extract/inject/delta helpers
    │   ├── privacy.py                  # Gaussian (ε,δ)-DP mechanism
    │   └── experiments.py              # FLExperiment (baseline vs FL comparison)
    │
    ├── prediction/
    │   ├── prediction_pipeline.py      # Full inference orchestration
    │   └── conformal.py                # ConformalPredictor (prediction sets)
    │
    ├── utils/
    │   ├── logger.py
    │   └── metrics.py
    │
    └── data/
        ├── claims_database.db
        ├── raw/
        ├── synthetic/                  # Generator reference CSVs (CPT catalog, chargemaster, CARC, payers)
        ├── processed/
        │   ├── default/                # preprocessor.pkl, vocabularies.pkl
        │   ├── hospital_a/
        │   └── ...
        └── models/
            ├── default/                # All model artifacts for default client
            ├── hospital_a/
            ├── hospital_b/
            └── global/                 # global_trunk.pkl, federation_history.pkl
```

---

## Key Components

### 1. Preprocessing (`preprocessing/data_preprocessing.py`)
- `DataPreprocessor(client_id)` — all DB queries filter by `client_id`
- Clean: duplicates, missing values (median/UNKNOWN fill)
- Feature engineering: 30+ features (temporal, financial, complexity, demographic bins)
- `encode_categorical_features(fit=False)` — assigns `-1` to unseen values at inference
- `normalize_numerical_features(fit=False)` — StandardScaler
- Saved to `data/processed/{client_id}/preprocessor.pkl`

### 2. Standard Embedding Network (`embedding/embedding_network.py`)
- 9 categorical features → separate 50-dim lookup tables → concatenate → Dense(256→128→**64**)
- Output: 64-dim representation per claim fed into classifiers (not raw label-encoded integers)
- `get_trunk_weights()` / `set_trunk_weights()` / `train_fedprox()` — FL integration
- `EmbeddingPipeline(client_id)` — `fit()`, `transform()`, `load()`

### 3. Contrastive Embedding Network (`embedding/contrastive.py`) — `--contrastive`
- Two-stage: **Stage 1** SupConLoss pretrain (pulls same-category, pushes different-category) → **Stage 2** CrossEntropy fine-tune
- `SupConLoss`: L = −Σᵢ (1/|P(i)|) Σₚ log[exp(zᵢ·zₚ/τ) / Σₐ≠ᵢ exp(zᵢ·zₐ/τ)]
- Drop-in for `EmbeddingPipeline`; same `transform()` API

### 4. Clinical NLP (`embedding/text_embedding.py`) — `--text-embeddings`
- Encodes the previously unused `denial_reason` VARCHAR(255) column
- Primary: ClinicalBERT mean-pool token embeddings → PCA to 64-dim
- Fallback: TF-IDF (max 1,000 features) + TruncatedSVD to 64-dim
- 64-dim text vectors appended to `X_aug` in Step 3.6 of training

### 5. Carrier Clustering (`models/clustering/carrier_clustering.py`)
- `CarrierClusterer(client_id)` — queries only `client_id` claims
- K-means (default), Hierarchical, DBSCAN; silhouette score optimization (2–10 clusters)
- Saves to `data/models/{client_id}/carrier_clustering.pkl`

### 6. Cluster-Specific Classifiers (`models/classification/denial_classifier.py`)
- `DenialClassifier(models_dir)` — XGBoost RF, LightGBM GB, Keras NN; GPU-accelerated
- `ClusterSpecificClassifierTrainer(client_id)` — parallel or sequential per-cluster training
- Label remapping for non-consecutive XGBoost inputs; NaN handling via `SimpleImputer`

### 7. Ensemble Models (`models/classification/ensemble_model.py`)
- `ClusterEnsembleManager(client_id)` — Voting / Stacking / Weighted per cluster
- Saves to `data/models/{client_id}/ensemble_cluster_{id}.pkl`

### 8. Soft Mixture of Experts (`models/mixture_of_experts.py`) — `--use-moe`
- Replaces hard K-means + separate classifiers with learned soft routing
- `GatingNetwork` (MLP) → soft probabilities over N experts
- EM training: K-means init → gate pre-train → alternating gate/XGBoost-expert updates
- `predict_proba()` = Σₖ gate_k(x) × expert_k_proba(x)

### 9. Prediction Pipeline (`prediction/prediction_pipeline.py`)
- `PredictionPipeline(client_id)` — loads all models from client paths
- At inference: preprocess → embedding transform → cluster assign → ensemble → output
- Graceful fallback to label-encoded features if embedding model missing

### 10. Conformal Predictor (`prediction/conformal.py`) — `--conformal`
- Calibrate: threshold = ceil((n+1)(1-α))/n quantile of `1 − p(y_true|x)`
- `predict_set()`: C(x) = {y : p(y|x) ≥ 1−threshold}
- Guarantee: P(y_true ∈ C(x)) ≥ 1−α (marginal, finite-sample, distribution-free)
- `coverage()`, `efficiency()` (avg set size), `singleton_rate()`

### 11. Federated Learning (`federation/`)
- `FederationServer`: bootstraps global trunk → R rounds of FedAvg → distributes final trunk
- `local_training_round()`: injects global trunk → `train_fedprox()` → delta → optional DP noise
- `FedProx loss` = L_CE + (μ/2) ‖w_local − w_global‖²
- `(ε,δ)-DP`: clip delta to L2 norm S → Gaussian noise σ = S√(2 ln(1.25/δ))/ε
- `FLExperiment`: baseline vs FL comparison, ablation sweep, convergence plot

---

## CLI Reference

| Command | Key Flags | Purpose |
|---|---|---|
| `init-db` | `--client-id`, `--data-file` | Load data into database |
| `train` | `--client-id`, `--contrastive`, `--text-embeddings`, `--use-moe`, `--skip-embedding`, `--skip-data-load` | Train all model components |
| `predict` | `--client-id`, `--conformal`, `--significance` | Run inference |
| `stats` | `--client-id` | Per-client DB statistics |
| `list-clients` | — | Show all trained clients |
| `federated-train` | `--clients`, `--rounds`, `--local-epochs`, `--fedprox-mu`, `--epsilon`, `--delta`, `--retrain-classifiers` | Run FL across clients |
| `fl-experiment` | `--clients`, `--rounds`, `--ablation`, `--output-dir` | Baseline vs FL comparison |

---

## Data Flow

### Training
1. `init-db` — raw CSV/Excel → DB, tagged with `client_id`, dedup on `(client_id, claim_id)`
2. `preprocess_pipeline(fit=True)` — clean, engineer, encode, normalize → `preprocessor.pkl`
3. `EmbeddingPipeline.fit()` — train on X_train only (no leakage) → `embedding_network.h5`
4. (optional) `DenialReasonEncoder.fit()` — `denial_reason` text → 64-dim → `text_encoder.pkl`
5. `X_aug` = hstack(embeddings, numerical [, text])
6. `perform_carrier_clustering()` → cluster assignments → `carrier_clustering.pkl`
7. `ClusterSpecificClassifierTrainer` → XGBoost/LightGBM/NN per cluster → `*_cluster_*.pkl`
8. `ClusterEnsembleManager` → ensemble per cluster → `ensemble_cluster_*.pkl`
9. `AnomalyDetector.fit(X_aug)` → `anomaly_detector.pkl`
10. (optional) `ConformalPredictor.calibrate()` → `conformal_predictor.pkl`

### Prediction
1. Preprocess using saved `preprocessor.pkl` (fit=False)
2. Detect unseen categorical values → log warning
3. `EmbeddingPipeline.transform()` → 64-dim vectors
4. (optional) `DenialReasonEncoder.transform()` → append text vectors
5. Assign carrier clusters
6. `ClusterEnsembleManager.predict_proba()` → softmax scores
7. (optional) `ConformalPredictor.predict_set()` → prediction sets with coverage guarantee
8. Output: `predicted_category`, `confidence_score`, `cluster_id`, `is_anomaly`, `prob_*`, `prediction_set`

---

## Model Artifacts

```
data/
├── models/
│   ├── {client_id}/
│   │   ├── embedding_network.h5          # 64-dim Keras trunk
│   │   ├── contrastive_classifier.h5     # (if --contrastive)
│   │   ├── carrier_clustering.pkl        # K-means model + scaler
│   │   ├── {type}_cluster_{id}.pkl       # Per-cluster classifiers
│   │   ├── ensemble_cluster_{id}.pkl     # Per-cluster ensembles
│   │   ├── anomaly_detector.pkl          # z-score detector
│   │   ├── conformal_predictor.pkl       # (if conformal enabled)
│   │   └── moe/                          # (if --use-moe)
│   │       ├── moe_gate.pkl
│   │       ├── moe_experts.pkl
│   │       └── moe_meta.pkl
│   └── global/
│       ├── global_trunk.pkl              # FL global Dense trunk weights
│       └── federation_history.pkl        # Per-round metrics log
└── processed/
    └── {client_id}/
        ├── preprocessor.pkl              # Scaler + encoders + feature stats
        ├── vocabularies.pkl              # Embedding vocab per categorical feature
        └── text_encoder.pkl              # (if --text-embeddings)
```

---

## Database Schema

All tables carry `client_id` for multi-tenant isolation:

| Table | Key Columns | Notes |
|---|---|---|
| **claims** | `client_id`, `claim_id`, 23 claim attributes, `denial_reason` | Composite unique `(client_id, claim_id)` |
| **claim_predictions** | `client_id`, `claim_id`, `predicted_category`, `confidence_score`, `is_anomaly` | No ORM FK — joined manually |
| **carriers** | `client_id`, `carrier_id`, `carrier_name`, `payer_id`, `cluster_id` | Scoped per client |
| **clusters** | `client_id`, `cluster_id`, `n_carriers`, `avg_denial_rate` | Scoped per client |
| **model_metadata** | `client_id`, `model_name`, `model_type`, `accuracy`, `model_path` | Per-client model tracking |
| **denial_categories** | `category_code`, `category_name` | Global reference (shared across clients) |

---

## Configuration (`config/config.py`)

| Config Dict | Key Parameters |
|---|---|
| `PREPROCESSING_CONFIG` | 9 categorical features, 6 numerical, 70/10/20 split, random_state |
| `EMBEDDING_CONFIG` | embedding_dim=50, epochs=50, batch=256, lr=0.001, patience=5 |
| `CLUSTERING_CONFIG` | algorithm=kmeans, n_clusters=5, max=10, silhouette_threshold=0.5 |
| `CLASSIFICATION_CONFIG` | RF(100 est, depth 20), GB(100 est, lr=0.1), NN([128,64,32]) |
| `ENSEMBLE_CONFIG` | method=stacking, voting=soft, meta=logistic_regression |
| `PREDICTION_CONFIG` | confidence_threshold=0.7, anomaly_threshold=0.05 |
| `FEDERATION_CONFIG` | n_rounds=10, local_epochs=5, fedprox_mu=0.01, dp_enabled=False, dp_epsilon=1.0 |
| `CONTRASTIVE_CONFIG` | temperature=0.07, projection_dim=128, pretrain_epochs=30, finetune_epochs=20 |
| `TEXT_EMBEDDING_CONFIG` | model=ClinicalBERT, output_dim=64, max_length=128, fallback=tfidf |
| `CONFORMAL_CONFIG` | significance=0.1 (→ 90% coverage), calibration_split=0.15 |
| `MOE_CONFIG` | n_experts=5, gate_hidden_dim=64, joint_iterations=15 |

`get_client_paths(client_id)` — auto-creates and returns `{models_dir, processed_dir}`.

---

## Federated Learning Design

### What is federated vs local

```
FEDERATED (shared, updated every round):
  Dense trunk — Dense(256) → Dense(128) → Dense(64)
  Universal denial-pattern representations

LOCAL (never shared, stays on each hospital):
  Embedding lookup tables  — vocab sizes differ per hospital
  StandardScaler / LabelEncoders
  Carrier clustering model
  XGBoost / LightGBM classifiers
  Output classification head (n_classes varies)
  Raw claims data
```

### FedProx Protocol

```
W₀ ← bootstrap from first available client

FOR round r = 1..R:
  Select fraction C of clients
  Each client k:
    inject W_r → train E epochs (L = L_CE + μ/2·‖w−W_r‖²) → ΔW_k
    (optional) clip ΔW_k to L2 norm S → add Gaussian noise σ=S√(2ln(1.25/δ))/ε
  W_{r+1} = W_r + Σₖ (nₖ/N) · ΔW_k

distribute W_R → all clients → local classifier retraining
```

### Academic Novelty Claims

| Claim | Justification |
|---|---|
| First FL system for multi-payer claims denial | No published prior work found |
| Heterogeneous vocabulary FL | Dense trunk federated; vocabulary-specific embedding lookups stay local |
| FedProx for payer non-IID | Proximal term prevents drift on heterogeneous hospital data |
| Hybrid federation model | Neural trunk federated; XGBoost classifiers remain local (tree-based FL unsolved) |
| (ε,δ)-DP on weight updates | Formal HIPAA-aligned privacy guarantee on the model update channel |
| Personalisation via cluster classifiers | Global trunk + local cluster experts = pFL without extra fine-tuning stage |

---

## Setup & Quick Start

### 1. Environment

```bash
cd MSC/src
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # Linux/Mac

pip install -r requirements.txt

# Optional: ClinicalBERT text embeddings
pip install transformers torch

# Optional: GPU acceleration
pip install xgboost lightgbm cupy-cuda12x
```

### 2. Single Client (Baseline)

```bash
python app.py init-db --data-file data/dataset.xlsx
python app.py train   --data-file data/dataset.xlsx
python app.py predict --input data/sample_claims.xlsx --output predictions.csv
python app.py stats
streamlit run streamlit_app.py
```

### 3. Multi-Client

```bash
python app.py init-db --client-id hospital_a --data-file data/a.xlsx
python app.py train   --client-id hospital_a --data-file data/a.xlsx

python app.py init-db --client-id hospital_b --data-file data/b.xlsx
python app.py train   --client-id hospital_b --data-file data/b.xlsx

python app.py predict --client-id hospital_a --input claims.csv --output out.csv
python app.py list-clients
python app.py stats   --client-id hospital_a
```

### 4. Novel AI Features (opt-in)

```bash
# Supervised contrastive embedding pretraining
python app.py train --client-id hospital_a --contrastive

# ClinicalBERT text features from denial_reason
python app.py train --client-id hospital_a --text-embeddings

# Soft Mixture of Experts (learned routing)
python app.py train --client-id hospital_a --use-moe

# All three combined
python app.py train --client-id hospital_a --contrastive --text-embeddings --use-moe

# Conformal prediction sets (90% coverage guarantee)
python app.py predict --client-id hospital_a \
    --input claims.csv --output results.csv --conformal --significance 0.1
```

### 5. Federated Learning

```bash
# Basic federated training (FedProx, 10 rounds)
python app.py federated-train \
    --clients hospital_a,hospital_b,hospital_c \
    --rounds 10 --local-epochs 5 --fedprox-mu 0.01

# With differential privacy
python app.py federated-train \
    --clients hospital_a,hospital_b \
    --rounds 10 --epsilon 1.0 --retrain-classifiers

# Post-federation: retrain local classifiers preserving global trunk
python app.py train --client-id hospital_a --skip-data-load --skip-embedding

# Experiment: baseline vs FL, convergence plot, ablation sweep
python app.py fl-experiment \
    --clients hospital_a,hospital_b --rounds 10 --ablation
```

### 6. Full Research Pipeline

```bash
# 1. Load data
python app.py init-db --client-id hospital_a --data-file data/a.xlsx
python app.py init-db --client-id hospital_b --data-file data/b.xlsx

# 2. Local training (contrastive + text features)
python app.py train --client-id hospital_a --contrastive --text-embeddings
python app.py train --client-id hospital_b --contrastive --text-embeddings

# 3. Federated training with DP
python app.py federated-train \
    --clients hospital_a,hospital_b --rounds 10 \
    --fedprox-mu 0.01 --epsilon 1.0 --retrain-classifiers

# 4. Experiment report
python app.py fl-experiment --clients hospital_a,hospital_b --rounds 5 --ablation

# 5. Predict with conformal sets
python app.py predict --client-id hospital_a \
    --input new_claims.csv --output results.csv --conformal
```

---

## Project Statistics

| Metric | Value |
|---|---|
| Python source files | 25+ (core modules) |
| Total lines of code | ~6,500+ |
| Database tables | 6 |
| Novel AI contributions | 7 |
| ML models per training run | 3 types × N clusters + N ensembles (~15–30) |
| Engineered features | 30+ (9 categorical + 6 numerical base + text + 15+ derived) |
| Config parameters | 80+ across 11 config dicts |
| CLI subcommands | 8 |
| Streamlit dashboard pages | 9 |
| Federation package files | 6 |
| Embedding module files | 3 |

---

## Synthetic Data Generation

The original `default` client data is anonymised and unrealistic (95.85% denial rate, zero charges, placeholder payer names such as `Insurance_15140`, one CPT value). To train and evaluate on realistic data, `src/generate_synthetic_claims.py` writes three additional **fictional** clients into the same `claims` table. The `default` client is never modified; the script only deletes and rewrites its own three client IDs, in a single transaction (idempotent, fixed seed).

```bash
cd src
python generate_synthetic_claims.py            # generate, verify-by-design, store in claims_database.db
python generate_synthetic_claims.py --dry-run  # statistics only, no DB write
python app.py stats --client-id hospital_a     # confirm
python app.py train --client-id hospital_a --skip-data-load
```

### Clients (non-IID by design, for the federated experiments)

| Client | Profile | Claims | Denial rate | Carrier names | Distinguishing behaviour |
|---|---|---|---|---|---|
| `hospital_a` | Academic medical center, TX | 120,000 | 11.7% | 585 | ED/inpatient/imaging heavy, highest chargemaster (×1.45), electronic rebilling |
| `hospital_b` | Orthopedic & spine institute, FL | 80,000 | 12.7% | 531 | PT/imaging/procedures, heavy auto (PIP) and workers' comp, more appeals and record submissions |
| `hospital_c` | Family & pediatric primary care, OH | 50,000 | 9.0% | 562 | Preventive/vaccines/labs, young and Medicaid-heavy, lowest charges (×0.90), fax rebilling, more patient billing |

Service dates 2023-01-01 to 2025-06-30. Totals: 250,000 claims, 751 distinct carrier names, 125 payer IDs, 94 CPT/HCPCS codes, 77 ICD-10-CM codes.

### Generation rules

| Aspect | Rule |
|---|---|
| **Payers** | Real US brands: national commercial (UnitedHealthcare, Aetna, Cigna, Humana, Anthem, Kaiser, ...), 30 BCBS plans, Medicare Part B contractors, Medicare Advantage brands, state Medicaid and managed-care plans, workers' comp, auto/PIP, TRICARE. Brand × product × state-licensed entity gives high cardinality (`UnitedHealthcare of Texas - Choice Plus`). Popularity is long-tailed (largest payer ≈ 4% of claims, 19 singletons). A subscriber has one payer, chosen by age, state and the client's payer-type mix. Only a few payer IDs are real (UHC 87726, Aetna 60054, Cigna 62308, Humana 61101, BCBS TX 84980, Florida Blue 00590); the rest are illustrative 5-digit IDs shared by a brand's variants. |
| **Procedures and diagnoses** | Real CPT/HCPCS codes (E/M, ED, labs, imaging, PT, surgery, vaccines, infusions, behavioural health, OB) with ICD-10-CM codes matched to the procedure group. Age and sex constraints apply (no male obstetric claims, paediatric preventive codes only for children). |
| **Charges** | Each client has a chargemaster: exactly one charge per CPT per client (national base × client multiplier × fixed jitter). `claim_amount` = charge × units. |
| **Allowed / paid** | Allowed per unit is a fixed function of (payer, CPT), derived from the national base rate and the payer's rate factor (Medicare ≈ 0.30, Medicaid ≈ 0.24, commercial 0.45–0.65, ...). Paid = allowed − patient responsibility (copay/coinsurance, Medicare 20%, Florida PIP 80% rule), plus about 4% underpayments. |
| **Denial probability** | Payer-type base rate × payer multiplier × client multiplier × CPT-group factor (advanced imaging ×1.7, surgery ×1.5, PT ×1.35, preventive ×0.6) × charge-size factor. Overall rate about 11%. |
| **Denial reasons** | X12 Claim Adjustment Reason Codes stored as group + code (`CO197`, `CO50`, `CO16`, ...), same format as the source data. 26 codes, descriptions verified against x12.org/codes/claim-adjustment-reason-codes. Weights depend on CPT group, payer type and payer-specific profile. Paid claims carry informational codes (`CO45`, `PR2`, `PR3`). |
| **Signal in the data** | `CO29` has late filing lag; `CO11` has a mismatched diagnosis; `CO5` a wrong place of service; `CO18`/`OA18` rows are true duplicates of an earlier claim; `CO197`/`CO50` rise with charge size and for imaging/surgery. |
| **`denial_category`** | Keeps the source meaning: the follow-up **action** on a denial (`REBILLED_E`, `APPEALED`, `WRITE_OFF`, ...), drawn from a reason-code → action matrix with modifiers for claim size, payer type and client workflow style. Paid claims are `DEFAULT`. |
| **Other fields** | NPI-style provider IDs mapped to specialties, repeat subscribers with stable age/sex/state, weekday-weighted dates, submission lag, payer-dependent days to process. |
| **Side tables** | `carriers` rows per client (claim count, denial rate). `clusters` are left for training to create. |

### Resulting distributions

Top denial reasons (share of denials): `CO197` 15%, `CO50` 10%, `CO16` 10%, `CO97` 7%, `CO22` 7%, `CO109` 5%, `CO31` 4%, `CO29` 4%, `CO18` 4%, `CO27` 4%. Top actions: `WRITE_OFF` 18%, `APPEALED` 17%, `REBILLED_E` 16%, `PENDING_RESOLUTION` 13%, `PATIENT_BILLED` 8%, down to `REBILLED_F` 0.7% and `CHECK_RE_ISSUE_REQUESTED` 0.5%.

### Checks run before storing

One charge per (client, CPT); one allowed amount per (payer, CPT); allowed ≤ charge and paid ≤ allowed; unique claim IDs; no nulls; no sex- or age-impossible procedures. The duplicate (subscriber, CPT, date) rows are the intended `CO18` duplicates.

### Reference files (`src/data/synthetic/`)

`cpt_catalog.csv`, `chargemaster_by_client.csv`, `carc_reference.csv` (code and X12 description), `payer_master.csv`.

### Caveats

- The data is synthetic. CPT charges, allowed amounts and payer behaviour are plausible approximations, not real fee schedules or contracts, and the three organisations are fictional. Claims about real-world payer performance must not be drawn from it.
- Paid claims carry informational `denial_reason` codes, so using `denial_reason` as a model feature would leak the label. The source data has the same property.
- Trained models from January still live in the legacy flat folder `src/data/models/`; the per-client path `models/default/` is empty, which is why `app.py predict` fails for `default`. The three new clients have no models yet.

---

## Testing & Validation

1. **Quick Start** (`quick_start.py`) — end-to-end pipeline smoke test with synthetic data
2. **Cross-Validation** — 5-fold within each carrier cluster
3. **Train/Val/Test Split** — 70/10/20, stratified by denial category
4. **Conformal Coverage Check** — `ConformalPredictor.coverage()` verifies empirical ≥ 1−α
5. **FL Convergence** — `FLExperiment.run_fl_rounds()` tracks accuracy per round
6. **Ablation Sweep** — `FLExperiment.run_ablation()` sweeps μ and ε
7. **Privacy Accounting** — `compute_privacy_cost()` reports total ε via advanced composition
8. **Per-Cluster Evaluation** — independent accuracy/F1 per carrier segment

---

## Related Project: CLAIM_VIEWER

A parallel Streamlit analytics application for interactive claim analysis using GNN-based clustering, Apriori pattern mining, Transformer attention visualization, MySQL backend, and GPU acceleration (cuPy/cuML). Technologies: Streamlit, PyTorch, scikit-learn, Plotly, NetworkX, MySQL.

---

## Security & Privacy

- **PHI Protection** — data de-identification in preprocessing
- **Multi-Tenant Isolation** — `client_id` on all DB tables; client-scoped queries throughout
- **Federated Privacy** — raw claims never leave each hospital; only weight deltas shared
- **(ε,δ)-Differential Privacy** — optional Gaussian mechanism on FL weight updates
- **HIPAA Alignment** — designed for healthcare data standards

---

## Research Contributions

**Theoretical** — Novel integration of FedProx FL with heterogeneous vocabulary embeddings; supervised contrastive pretraining for denial category representation; conformal prediction for statistically-valid healthcare decision support; soft MoE for payer-heterogeneous routing.

**Practical** — Multi-client deployable system; collaborative learning without PHI sharing; actionable prediction sets; ClinicalBERT-enhanced features from unstructured denial text.

**Policy** — Evidence-based denial factor analysis; HIPAA-compliant collaborative model training; replicable framework for revenue cycle management analytics.

---

## Changelog

| Date | Version | Change |
|---|---|---|
| Dec 2026 | 2.2.0 | Carrier-first knowledge graph for denied claims (`src/knowledge_graph/`, Streamlit page); denied-only experiments on 5 hospital extracts, 3 seeds (`experiments/`); thesis results chapters revised |
| Oct 2026 | 2.1.0 | Synthetic realistic multi-client data (`generate_synthetic_claims.py`): 3 clients, 250k claims, real payers/CPTs, X12 CARC reason codes |
| Jun 2026 | 2.0.0 | Soft MoE, Conformal Prediction, Clinical NLP, SupCon, FL Experiments (Phase 4) |
| Jun 2026 | 1.4.0 | Federated Learning Phase 3 — `federated-train` CLI, `skip_embedding` flag |
| Jun 2026 | 1.3.0 | Federated Learning Phase 1 & 2 — federation package, FedProx, DP mechanism |
| Jun 2026 | 1.2.0 | Multi-client support — `client_id` isolation across all 11 modules |
| Jun 2026 | 1.1.0 | Embedding integration fix — 64-dim vectors now flow into classifiers |
| Jun 2026 | 1.0.0 | Initial implementation — embedding, clustering, classifiers, ensembles |

### Bug Fixes

**SQLAlchemy relationship error (Jun 2026)** — Removing the FK from `ClaimPrediction.claim_id` for multi-client support broke the ORM `Claim.predictions` relationship, crashing the mapper at initialization. Fix: removed both `relationship()` declarations — ORM navigation is not used anywhere in the codebase; tables are joined via explicit queries where needed.

**`filter_by()` on column-projection query (Jun 2026)** — `session.query(Claim.carrier_name, Claim.payer_id).filter_by(client_id=...)` is unreliable across SQLAlchemy versions on column-level (non-model) queries. Fix: replaced with explicit `filter(Claim.client_id == self.client_id)`.

---

**Status**: Implementation Complete  
**Version**: 2.0.0  
**Date**: June 2026  
**Institution**: University of Moratuwa, Sri Lanka — CS5902 Research Seminar  
**Author**: Dasanayaka D.G.B.M.H.C.
