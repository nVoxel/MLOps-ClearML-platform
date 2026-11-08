# MLOps ClearML platform

Course project for "MLOps для DevOps": a self-hosted MLOps platform built on
[ClearML](https://clear.ml) and Kubernetes, demonstrated on the Amazon Reviews
sentiment-analysis task.

## Target scope

| Points | Feature | Status |
|---|---|---|
| 4 | ClearML Server on Kubernetes, experiment tracking, dataset versions | done |
| 5 | ClearML Agent, data preparation pipeline | done |
| 6 | Model training, metric/sample/model logging, remote runs on the agent | planned |
| 7 | ClearML Serving + Streamlit UI | planned |
| 8 | Triton Inference Server, canary / A-B deployment strategies | planned |
| 9 | Production monitoring, alerts, quality and performance metrics | planned |

## Environment

Single-node [k3s](https://k3s.io) cluster on an Ubuntu 24.04 VM
(8 vCPU, 22 GB RAM, 100 GB disk) on the home LAN.

| Service | URL |
|---|---|
| ClearML Web UI | http://192.168.1.15:30080 |
| ClearML API | http://192.168.1.15:30008 |
| ClearML Files | http://192.168.1.15:30081 |

## Repository layout

```
infra/
  helm/clearml/values.yaml           ClearML server Helm values (no secrets)
  helm/clearml-agent/values*.yaml    ClearML Agent (k8s glue), one release per queue
  images/clearml-k8s-glue/           glue image: clearml-agent 3.x on Python 3.11
  scripts/gen-clearml-secrets.sh     generates server keys and web login on the host
  scripts/deploy-clearml.sh          installs / upgrades the ClearML server
  scripts/build-glue-image.sh        builds the glue image and loads it into k3s
  scripts/deploy-clearml-agent.sh    creates queues, installs / upgrades the agents
  scripts/rotate-agent-credentials.sh replaces the agent API key
sentiment/
  config.py                          project, dataset, queue and source-data names
  text.py                            review text cleaning (stdlib only, reused in serving)
  data/upload_raw.py                 uploads raw data as ClearML dataset versions
  data/io.py                         helpers to fetch dataset versions into pandas
  pipelines/data_prep.py             data preparation pipeline
  train.py                           tracked TF-IDF training run
requirements.txt                     runtime pins exported from uv.lock, used by agent tasks
```

## Python environment

Python 3.11 managed by [uv](https://docs.astral.sh/uv/). `scikit-learn` and
`numpy` are pinned to the versions shipped in the `clearml-serving` inference
image, so pickled models load there unchanged.

```bash
uv sync
uv run clearml-init   # paste credentials from Settings -> Workspace in the web UI
```

## Data

Source: [`fancyzhx/amazon_polarity`](https://huggingface.co/datasets/fancyzhx/amazon_polarity)
(Apache-2.0), pinned to a fixed commit. Labels: `0` negative, `1` positive.

```bash
uv run python sentiment/data/upload_raw.py
```

| Dataset | Version | Content |
|---|---|---|
| `amazon-reviews-raw` | 1.0 | batch 0 (40k reviews) |
| `amazon-reviews-raw` | 1.1 | 1.0 + batch 1 (80k) |
| `amazon-reviews-raw` | 1.2 | 1.1 + batch 2 (120k) |
| `amazon-reviews-holdout` | 1.0 | 20k reviews from the source test split |

Each version is a child of the previous one and stores only its new batch.
Every version carries a preview table and label / review-length histograms.
The holdout set is shared by all experiments so their metrics are comparable.

## Data preparation pipeline

[`sentiment/pipelines/data_prep.py`](sentiment/pipelines/data_prep.py) turns a
raw dataset version into a version of `amazon-reviews-prepared`:

| Step | What it does |
|---|---|
| `clean` | validates columns and labels, builds the model input (cleaned title + body, see `sentiment/text.py`), drops duplicates and reviews under `min_words` |
| `split` | stratified train / validation split (`val_size`, `seed`) |
| `publish` | stores `train.parquet` + `val.parquet` as a new prepared version named after the raw version, with row counts and the source raw dataset id as metadata |

```bash
uv run python sentiment/pipelines/data_prep.py                    # on the agents
uv run python sentiment/pipelines/data_prep.py --raw-version 1.1  # a specific raw version
uv run python sentiment/pipelines/data_prep.py --local            # everything in-process
```

Remote runs enqueue the controller on `services`; it launches each step on
`default`. Steps are cloned from GitHub at the current commit, so push first.
The pipeline can be re-run from the UI (Pipelines -> data preparation -> New run)
with different parameters.

## Experiments

```bash
uv run python sentiment/train.py --dataset_version 1.2 --model logreg
uv run python sentiment/train.py --dataset_version 1.2 --model nb
```

Each run records its parameters (`Args` section, editable when the task is
cloned), the dataset versions it used, holdout metrics (accuracy, F1, ROC AUC),
a classification report, a confusion matrix, sample predictions, the most
confident errors and the fitted pipeline as a ClearML model.

## Deploying the platform

On the cluster host, with `kubectl` and `helm` configured:

```bash
./infra/scripts/deploy-clearml.sh
```

The script generates random server credentials into `~/.mlops-secrets`
(never committed), stores the apiserver overrides in a Kubernetes Secret and
installs the `clearml/clearml` chart into the `clearml` namespace.
The web login is in `~/.mlops-secrets/web-login.txt`.

```bash
./infra/scripts/build-glue-image.sh
./infra/scripts/deploy-clearml-agent.sh
```

The upstream glue image (`allegroai/clearml-agent-k8s-base`) runs Python 3.6
and can only run `clearml-agent` 1.9.3, which cannot re-queue tasks on ClearML
Server 2.x. `build-glue-image.sh` builds a replacement with buildah
(`clearml-agent` 3.0.3, `kubectl`, the matching glue launcher, all checksum
pinned) and imports it into k3s' containerd, so no registry is needed.

`deploy-clearml-agent.sh` deploys the ClearML Agent in Kubernetes glue mode: a small glue pod per queue
(`default`, `services`) that starts a separate pod for every task. Task pods
use `python:3.11-bookworm` and share node-local pip and ClearML caches. A
read-only GitHub token in `~/.mlops-secrets/github.env` (`GIT_USER`,
`GIT_PASS`) lets them clone this private repository.
