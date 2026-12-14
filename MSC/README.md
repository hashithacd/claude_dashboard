# Denial reason and action suggestion for denied US healthcare claims

MSc project, Department of Computer Science & Engineering, University of Moratuwa.

For a claim already flagged as denied, the system ranks the likely denial reason codes and the
usual follow-up action, with the number of past claims behind each suggestion. The final method is
a carrier-first knowledge graph (`src/knowledge_graph/`); the earlier carrier-clustered neural
pipeline and the federated-learning code are kept as the comparison.

No claims data is stored in this repository. You add the data yourself after cloning.

## 1. Clone

```bash
git clone <repository-url> project
cd project
git checkout knowledge-graph-denied-only
cd MSC/src
```

## 2. Set up Python (3.10 or 3.11 recommended)

```bash
python -m venv .venv
.venv\Scripts\activate            # Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
```

## 3. Add the data

Put the claims in `MSC/src/data/input/` in one of two forms:

- **Raw extract**: copy the extract file (`.xlsx` or `.csv`) into `data/input/` as it is. Its own
  column names (`case_id, dos, insurance_name, patientState, doctor_profile, denial, primary_dx,
  action, ...`) are mapped on load. A claim whose action is `DEFAULT` is loaded as paid, every
  other claim as denied.
- **Template**: fill `data/input/claims_input.csv`, whose header is already in place. The columns
  are listed in `src/README.md`.

If both are present the filled template is used; otherwise the newest `.xlsx`/`.csv` in
`data/input/`. `--data-file <path>` picks a file explicitly.

The knowledge-graph step needs `denial_reason`, `denial_category` and `subscriber_state`
(`denial`, `action` and `patientState` in the raw extract). Each of the five largest subscriber
states is treated as one hospital.

## 4. Run

```bash
python run.py check     # packages and input file
python run.py load      # load the input file into the local SQLite database
python run.py kg        # knowledge-graph evaluations -> data/results/*.json
python run.py train     # earlier carrier-clustered models (slow, uses TensorFlow)
python run.py test      # unit tests of the knowledge-graph package (no data needed)
python run.py app       # Streamlit application
python run.py all       # check, load, kg, train
```

`--client-id <name>` keeps several data sets apart in the same database. Loading is row by row
and can take a long time for several hundred thousand claims; run it once, the later steps read
the database.

The database (`data/claims_database.db`), trained models, logs and results are created under
`src/data/` and `src/logs/` and are not part of the repository.

## Reproducing the experiment tables

The scripts in `MSC/experiments/` read the same database and write the result files used in the
dissertation (`experiments/results_*.json`, already committed). Run them from `MSC/experiments/`
after `run.py load`, for example:

```bash
python denied_only_experiments.py      # carrier-clustered classifiers on the denied claims
python carrier_knowledge_graph.py      # graph paths and baselines
python kg_conformal.py                 # conformal sets for the graph
```

Re-running them overwrites the committed result files.

## Layout

| Path | Contents |
|---|---|
| `src/knowledge_graph/` | Carrier-first graph, back-off estimator, evaluation, count sharing, tests |
| `src/database/` | SQLAlchemy models and the data loader |
| `src/federation/` | FedProx client/server for the neural trunk |
| `src/models/`, `src/embedding/`, `src/prediction/` | Earlier carrier-clustered pipeline |
| `src/pages/`, `src/streamlit_app.py` | Streamlit application |
| `src/run.py`, `src/app.py` | Command-line entry points |
| `experiments/` | Experiment scripts and their result files |
