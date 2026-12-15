# ML Deduplication

Machine-learning based entity deduplication for activation flows: the pipeline
learns which pairs of entities ("acteurs")
refer to the same entity and clusters them accordingly, so that
duplicates can be merged.

Unlike the historical [clustering-deduplication](clustering-deduplication.md)
approach (TF-IDF + fuzzy similarity run on Airflow), this project trains a
supervised model on labeled data. **The XGBoost implementation is the current
production path**, and the focus of this page.

```mermaid
flowchart LR
    subgraph DatasetCreation["📊 Dataset creation (labeled entities)"]
        A["Manual labeling CSVs (Clusterisation, suggestions, inference annotations)"]
        B["Database queries (clusters, nearby clusters, singletons)"]
        C["Balanced entities parquet (identifiant_unique, cluster_id, example_type)"]
        A --> C
        B --> C
    end

    subgraph FeaturesEngineering["⚙️ Features engineering"]
        D["Entities parquet"]
        E["SQL enrichment (entity attributes)"]
        F["Preprocessing + cluster-level train/test split"]
        G["Features dataset parquet"]
        D --> E --> F --> G
    end

    subgraph Training["🧠 Training pipeline"]
        H["Features dataset parquet"]
        I["Blocking + pairwise features"]
        J["K-fold CV: threshold selection + calibration"]
        K["Final training on full train split"]
        L["Evaluation on test split"]
        M["Logs: model.json, calibrator.pkl, training_results.json, predictions"]
        H --> I --> J --> K --> L --> M
    end

    subgraph Deployment["🚀 Deployment"]
        N["Docker image (model baked at /model)"]
        O["CI build & push to Scaleway registry"]
        P["Airflow DAG on ephemeral Scaleway instance"]
        N --> O
        O --> P
    end

    C --> D
    G --> H
    M --> N
```

## Project layout and setup

`ml_deduplication/` is a **standalone project**: it has its own `pyproject.toml`
and `uv.lock`. It requires **Python ≥ 3.13** and
[`uv`](https://docs.astral.sh/uv/).

```bash
cd ml_deduplication
uv sync                     # create .venv + install base deps (inference-only)
uv sync --group training    # + training/EDA deps (dedupe, splink, optuna, …)
```

Dependencies are split into groups:

- **base** (`[project].dependencies`) — the minimal set needed to run
  **inference** (`ml_deduplication.inference.xgboost.run_inference`).
- **`training`** — heavier training / EDA packages (`dedupe`, `splink`,
  `optuna`, `plotly`, …), installed via `uv sync --group training`
  (or `--all-groups`).
- **`dev`** / **`notebooks`** — dev tooling and notebook environment.

The Docker inference image installs only the base group (`uv sync --frozen
--no-dev`).

## Model landscape

Three model implementations exist in `ml_deduplication/ml_deduplication/modeling/`,
each with its own training and inference entry points. Only XGBoost is
production: it is what the Docker image and the Makefile serve.

| Model                                                                                                                                         | Status                | Training entry point                         | Inference entry point             |
| --------------------------------------------------------------------------------------------------------------------------------------------- | --------------------- | -------------------------------------------- | --------------------------------- |
| [**XGBoost**](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/ml_deduplication/ml_deduplication/modeling/xgboost/README.md) | **Production**        | `training.xgboost.training_pipeline_xgboost` | `inference.xgboost.run_inference` |
| [**Dedupe**](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/ml_deduplication/ml_deduplication/modeling/dedupe/README.md)   | Experimental (legacy) | `training.dedupe.training_pipeline_dedupe`   | `inference.run_inference`         |
| [**Splink**](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/ml_deduplication/ml_deduplication/modeling/splink/README.md)   | Experimental          | `training.splink.training_pipeline_splink`   | `inference.run_inference_splink`  |

## How the XGBoost solution works

The XGBoost pipeline (see
[`modeling/xgboost/README.md`](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/ml_deduplication/ml_deduplication/modeling/xgboost/README.md))
is a custom gradient-boosted classifier (`XGBoostBusinessRulesModel` in scikit-learn) trained on
engineered candidate pairs, with calibrated scores and business-rule-constrained
clustering:

1. **Blocking** (`blocking.py`) — generate candidate pairs with DuckDB using
   three predicates (matching `siren`, same `code_postal` prefix, geographic
   grid within 30 km), then deduplicate the union. Business rules filter out
   conflicting pairs during blocking (same `source_id`, different
   `acteur_type_id`, same `parent_id`, …).
2. **Feature engineering** (`features_engineering.py`) — compute pairwise
   similarity features: Jaro-Winkler on names/cities, SIRET/SIREN/telephone/
   code commune/code postal equality, address-embedding cosine distance, and
   geographic distance.
3. **Preprocessing** (`preprocessing.py`) — normalize strings, build address
   embeddings with `sentence-transformers`
   (`Lajavaness/sentence-camembert-large` model on Huggingface), assemble the training/prediction
   matrix.
4. **Model** (`model.py`) — an `XGBClassifier` trained on the pair features,
   followed by a logistic-regression **calibrator** that maps raw scores to
   calibrated probabilities (sigmoid).
5. **Clustering** (`clustering.py`) — a `ConstrainedUnionFind` connects pairs
   above a chosen threshold while enforcing business rules.

### Model artifacts

The production artifacts live in `ml_deduplication/models/xgboost/`:

| File                    | Content                                                                         |
| ----------------------- | ------------------------------------------------------------------------------- |
| `model.json`            | The trained XGBoost model (loaded by `XGBoostBusinessRulesModel.load`).         |
| `calibrator.pkl`        | The fitted sigmoid calibrator (`sklearn.linear_model.LogisticRegression`).      |
| `hyperparameters.json`  | The hyperparameters used to train the model (journal).                          |
| `training_results.json` | The evaluation report on the test split (`best_threshold`, metrics, see below). |

At inference, the threshold is read from `training_results.json["best_threshold"]`
unless overridden with `--model-threshold`.

## 1. Generate a dataset

The current way of building a training dataset is the **labeled-entities mode**
(`--dataset-type entities`): instead of pre-generating pairs, the tool produces a
balanced set of labeled **entities** (with their ground-truth cluster) and lets
the training pipeline derive candidate pairs itself. The older `pairs` mode,
which directly builds a labeled pairs dataset, still exists.

### 1.1 Dataset creation

```bash
# Labeled-entities mode (current)
python -m ml_deduplication.dataset.dataset_creation \
    --dataset-type entities \
    --datasets-path /path/to/csv/files \
    --database-uri "your_database_uri" \
    --dataset-output-path ./datasets/ml_dataset_custom.parquet \
    --num-examples-per-class 1000 \
    --nearby-distance-meters 50 \
    --nearby-clusters-ratio 0.5 \
    --name-similarity-threshold 0.9
```

`--datasets-path` / `--database-uri` fall back to the environment variables
**`ML_DATASETS_PATH`** and **`DATABASE_CONNECTION_URI`** when not passed.

**Data sources combined** to build the dataset:

- Offline (files from Google Sheets manual annotations):
  - **Manual ML labeling** — historical annotations from `Clusterisation *.csv`
    files.
  - **Manual labeling suggestions** — false positives, true negatives and true
    positives from the `false_positives_suggestions.csv`,
    `true_negatives_suggestions.csv` and `true_positives_suggestions.csv` files.
  - **ML inference manual labeling** — reviews of previous inference runs
    (`inference_annotation_*.csv`).
- **Online Database random sampling**:
  - **clusters** from the DB (entities sharing a known `parent_id`);
  - **nearby clusters** — entities of _distinct_ clusters within
    `--nearby-distance-meters` (default 50 m: shopping-mall "hard negatives",
    reliable because all of them have a known `parent_id`);
  - **singletons** — isolated entities near existing dataset entities, filtered
    to avoid likely duplicates (`--name-similarity-threshold`).

The dataset is balanced to `--num-examples-per-class` per label:
`--nearby-clusters-ratio` (default 0.5) controls how much of the remaining
budget comes from nearby clusters versus singletons.

**Output:** `ml_dataset_<date>_<dataset_type>.parquet` (e.g.
`ml_dataset_20260817_entities.parquet`) with columns `identifiant_unique`,
`cluster_id` (null for singletons) and `example_type`
(`manual` / `auto` / `auto_nearby` / `auto_singleton`).

### 1.2 Feature extraction

Enrich the labeled entities with full entity attributes (name, address, location..etc) and perform the
train/test split:

```bash
python -m ml_deduplication.dataset.features_creation \
    --dataset-type entities \
    --ml-dataset-filepath ./datasets/ml_dataset_20260817_entities.parquet \
    --database-uri "your_database_uri" \
    --dataset-output-path ./datasets/features_dataset_custom.parquet \
    --test-size 0.2
```

Process:

1. Write labeled entities to a temporary database table
   (`_ml_dataset_tmp`); the SQL enrichment script is selected by dataset
   type (`entities_features_generation.sql` in entities mode,
   `pairs_features_generation.sql` in pairs mode).
2. Run SQL queries to join entity attributes (both sides for pairs, the entity
   itself for entities).
3. Preprocess: strip / empty strings to `null`, fill latitude/longitude 0 and
   clip out-of-range coordinates.
4. Split into `train` / `test` at the **cluster level** (stratified on
   `example_type`), so no pair of a ground-truth cluster leaks between splits.

**Output:** `features_dataset_<date>_<dataset_type>.parquet` with all entity
features and a `split` column. `--ml-dataset-filepath` falls back to
**`ML_DATASET_FILEPATH`** and `--database-uri` to **`DATABASE_CONNECTION_URI`**.

## 2. Train a new model

Entry point (requires the `training` dependency group):

```bash
cd ml_deduplication
uv sync --group training

python -m ml_deduplication.training.xgboost.training_pipeline_xgboost \
    datasets/features_dataset_20260817_entities.parquet \
    [--mode simple|tuning] [--n-trials 30] [--n-splits 5] [--log-dir logs]
```

The pipeline (see `training/xgboost/training_pipeline_xgboost.py` and
`training/xgboost/training.py`):

1. **Embedding model** — loads `Lajavaness/sentence-camembert-large` via
   `sentence-transformers` for address-embedding features.
2. **K-fold cross-validation** on the train split: for each fold, train with
   early stopping (recording the best iteration), predict the dev fold, and
   pool the out-of-fold predictions.
3. **Calibration** — a sigmoid calibrator (`LogisticRegression`) is fitted on
   the out-of-fold predictions and reported with Brier score before/after
   calibration.
4. **Threshold selection** — candidates are scanned (in `simple` mode over
   `0.05..0.95` by default; in `tuning` mode over `0.75..1.0` by default) and
   first filtered to keep thresholds that allow to reach pairwise **precision ≥ 0.97** (with a fallback that relaxes
   the minimum recall down to 0.5 if nothing qualifies). The final threshold is
   the candidate threshold maximizing **mean B-cubed precision − 0.5 · std(B-cubed
   precision)** while keeping cluster-wise B-cubed recall ≥ the minimum recall.
5. **Final model** — trained on the full train split with
   `n_estimators = median(best_iterations)` of the folds (no early stopping).
6. **Test evaluation** — the final model (+ calibrator + threshold) is applied
   to the untouched test split; pairwise and cluster-wise reports are written
   out.

Default hyperparameters (used by `--mode simple`; the starting point for the
random search in `--mode tuning`):

```json
{
  "n_estimators": 1000,
  "max_depth": 2,
  "learning_rate": 0.3,
  "subsample": 0.7,
  "colsample_bytree": 0.9,
  "min_child_weight": 8,
  "gamma": 1.0,
  "reg_alpha": 0.0,
  "reg_lambda": 0.1,
  "scale_pos_weight": 1.2
}
```

**`--mode tuning`** runs a randomized search (seeded, `RANDOM_SEED=42`) over the
XGBoost hyperparameter space for `--n-trials` trials. Feature preprocessing /
folds are cached in `ml_deduplication/cache_artifacts/` so embeddings and
blocking are not recomputed per trial. The objective is
`mean B-cubed precision − 0.5 · std(B-cubed precision)` of the best threshold
per trial. Trials that do not meet the precision/recall targets are skipped.

### Artifacts

Results are written to `logs/training_<mode>_<timestamp>/`:

| File                                     | Content                                                          |
| ---------------------------------------- | ---------------------------------------------------------------- |
| `model.json`                             | The trained XGBoost model.                                       |
| `calibrator.pkl`                         | The fitted sigmoid calibrator.                                   |
| `hyperparameters.json`                   | The final hyperparameters used.                                  |
| `training_results.json`                  | The test evaluation report (see next section).                   |
| `training_test_pred_predictions.parquet` | Pair-level predictions with calibrated scores on the test split. |
| `training_test_pred_clusters.parquet`    | Predicted clusters on the test split.                            |

::: {note}
Training is **CPU-bound** (blocking + pairwise distance computation on top of a
large embedding model); a tuning run can take **minutes to hours**.
:::

## 3. Evaluate a trained model

`training_results.json` produced by the pipeline holds `best_threshold` plus
**pairwise** and **cluster-wise** metrics computed against the ground-truth
clusters of the test split. Metric implementations live in
`ml_deduplication/evaluation/` (`metrics/pairwise.py` and
`metrics/cluster.py`).

### Pairwise metrics

Pair-level precision / recall / F1 / Fβ (β=0.5) and TP / FP / FN counts — each
entity pair treated as a binary classification.

### Cluster-wise metrics

- **exact match** — a predicted cluster counts as positive only if it is
  strictly identical (same id set) to a ground-truth cluster: the strictest,
  "how many clusters are perfect" view.
- **B-cubed** (Bagga & Baldwin) — precision/recall computed per entity then
  averaged, naturally weighting by cluster size. Reported with and without
  true singletons (which always score 1.0 and inflate results).
- **purity report** — classifies every predicted cluster as `exact` (pure and
  complete), `under_merged` (pure but incomplete: recall lost) or
  `over_merged` (impure: distinct entities fused, precision lost). The most
  directly actionable metric for threshold/blocking tuning.
- **split report** — for each true cluster, how many predicted clusters its
  members were split into (`avg_split_factor`, most-split clusters). Symmetric
  view of `under_merged`.
- **sklearn** — ARI, homogeneity, completeness, V-measure: domain-independent
  sanity checks to follow across runs.

### Current production values (as of 2026-12-03)

| Family      | Metric                                       | Value                       |
| ----------- | -------------------------------------------- | --------------------------- |
| threshold   | `best_threshold`                             | 0.994                       |
| pairwise    | precision / recall / F1                      | 1.0 / 0.913 / 0.954         |
| pairwise    | Fβ (β=0.5), TP / FP / FN                     | 0.981, 1284 / 0 / 123       |
| clusterwise | exact-match precision / recall / F1          | 0.743 / 0.858 / 0.796       |
| clusterwise | B-cubed F1 (all / without singletons)        | 0.954 / 0.935               |
| clusterwise | purity: exact / under-merged / over-merged   | 344 / 119 / 0               |
| clusterwise | ARI / homogeneity / completeness / V-measure | 0.954 / 1.0 / 0.977 / 0.989 |

```{warning}
`ml_deduplication/evaluation/learning_curve.py` is still wired to the legacy
**Dedupe** pipeline (`training.dedupe.*` imports) and does **not** work with
XGBoost yet.
```

## 4. Deploy a trained model

### 4.1 Docker image + Makefile

The [Dockerfile](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/ml_deduplication/Dockerfile) builds a lean GPU-capable
inference image that:

- bakes the XGBoost model artifacts into the image at **`/model`** via the
  `MODEL_DIR` build arg (default `models/xgboost`);
- installs only the base dependency group (`uv sync --frozen --no-dev`);
- runs as non-root user `dedup` with a read-only `/app` and `/model` (writable
  `DUCKDB_TEMP_DIR=/home/dedup/duckdb-tmp` for the blocking step).

The [Makefile](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/ml_deduplication/Makefile) provides:

- **`make build`** — build for the host platform with `MODEL_DIR` baked in.
- **`make buildx`** — multi-arch (`linux/arm64,linux/amd64`) build and push
  (requires a registry).
- **`make run`** — run inference, mounting only the acteurs input and the
  output directory (the model is already in the image):

```bash
make run ACTEURS_FILE=data/acteurs.parquet                 # from a file
make run ACTEURS_TABLE=qfdmo_vueacteur DATABASE_URI=postgresql://...  # or a DB table
make run ACTEURS_FILE=data/acteurs.parquet MODEL_THRESHOLD=0.8 GPU=1
make run ACTEURS_FILE=data/acteurs.parquet LINKAGE_COLUMN=_dataset
make run ACTEURS_FILE=data/acteurs.parquet OUTPUT_TABLE=luis.inference_results DATABASE_URI=postgresql://...
```

CLI flags of `ml_deduplication.inference.xgboost.run_inference` (see
`inference/xgboost/run_inference.py`): `--model-path` (directory containing
`model.json`, `calibrator.pkl`, `training_results.json`), `--model-threshold`,
`--output-dir`, `--run-id`, `--split-by-departement` (process each department
separately to bound memory), `--embeddings-filepath`, `--batch-size` (streaming
inference with bounded memory; > 0 recommended for large inputs), `--device`
(`auto`/`cpu`/`cuda`), `--acteurs-table` / `--database-uri`,
`--acteurs_filepath`, `--linkage-column` (cross-dataset linkage: only
cross-dataset pairs are considered at blocking), `--output-table` (writes
clusters to `<output-table>_clusters` in the DB, tagged with `run_id`).

### 4.2 CI image build & push

[`.github/workflows/ml-deduplication-inference-build-and-push.yml`](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/.github/workflows/ml-deduplication-inference-build-and-push.yml)
builds and pushes the inference image to the Scaleway registry on:

- any branch push touching `ml_deduplication/**` → `ml-deduplication-inference-preprod`
  with tags `<sha>-preprod` and `preprod-latest`;
- push to `main` → `ml-deduplication-inference` with `<sha>-prod` and
  `prod-latest`;
- GitHub release published → `ml-deduplication-inference` with
  `<release-tag>-prod` and `prod-latest`.

All images go into a single shared namespace
`ns-ml-deduplication-inference` of `rg.fr-par.scw.cloud`, discrimination being
done through the image name and tags. Each build runs a **Trivy scan** before
push (`./.github/actions/trivy-scan-and-push`).

### 4.3 Airflow DAG + Scaleway scripts

The [`ml_deduplication_inference` DAG](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/data-platform/dags/ml_deduplication/dags/ml_deduplication_inference.py)
runs inference on an **ephemeral on-demand Scaleway instance**: it provisions
the instance, waits for readiness, runs the inference container, then destroys
everything — even on failure.

Lifecycle (see `data-platform/scripts/infrastructure/ml_deduplication_*.sh` and
the `ml_deduplication_cloud_init.tpl` user-data):

1. **create_instance** — picks the first zone where the GPU instance type
   (`L4-1-24G` / `L4-2-24G`) is available, creates a locked-down security group
   (SSH only), a flexible IP, and the instance with a cloud-init that installs
   Docker, logs into the private registry and pre-pulls the inference image.
2. **wait_for_ready** — polls until the instance is running and the image is
   pre-pulled (sentinel file).
3. **run_inference** — SSHes in and `docker run`s the inference image, reading
   acteurs from the warehouse DB (a temporary table holding the selected acteur
   pool, or `acteurs_table` param) and writing clusters back to
   `<output_table>_clusters` (tagged with `run_id`).
4. **destroy_instance** — terminates the instance, releases the IP, deletes the
   security group (`trigger_rule="all_done"`, always runs).

After inference, the DAG chains the same parent/suggestion logic as the
clustering DAG: select clusters, choose new parents, enrich parent data, prepare
and write suggestions.

Key params: `dry_run`, source/acteur-type inclusion & exclusion,
`dedup_enrich_fields` and parent-data priorities, `acteurs_table`, `output_table`
(no-op), `image_ref`, `limit_acteurs`, `model_threshold`, `linkage_column`,
`duckdb_memory_limit`, `batch_size`, `instance_type`, `use_gpu`,
`skip_cleanup`, `run_locally`.

Local development is supported via **`ML_DEDUPLICATION_RUN_LOCAL=1`** (or the
`run_locally` param): the create/wait/destroy tasks become no-ops and
`run_inference` runs the image with local `docker` instead of on a Scaleway
instance — ideal to iterate with `dag.test()` locally.

## Related documentation

- [Clustering & Deduplication (legacy)](clustering-deduplication.md) — the
  historical Airflow approach (selection, normalization, TF-IDF + fuzzy
  clustering); largely superseded for acteur dedup by this ML pipeline.
- Project README: [`ml_deduplication/README.md`](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/ml_deduplication/README.md)
- XGBoost model README:
  [`ml_deduplication/ml_deduplication/modeling/xgboost/README.md`](https://github.com/incubateur-ademe/quefairedemesobjets/blob/main/ml_deduplication/ml_deduplication/modeling/xgboost/README.md)
