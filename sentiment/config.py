"""Names shared by all ClearML tasks, datasets and models of the project."""

PROJECT = "Amazon Reviews"

RAW_DATASET = "amazon-reviews-raw"
PREPARED_DATASET = "amazon-reviews-prepared"
HOLDOUT_DATASET = "amazon-reviews-holdout"

DEFAULT_QUEUE = "default"  # experiments and pipeline steps
SERVICES_QUEUE = "services"  # pipeline controllers

LABELS = {"negative": 0, "positive": 1}
# Human-readable label names for plots, tables and the UI (index == label id).
LABEL_NAMES = ["негативный", "позитивный"]

# Source data: https://huggingface.co/datasets/fancyzhx/amazon_polarity (Apache-2.0).
# Pinned to a commit so every dataset version is reproducible.
HF_REPO = "fancyzhx/amazon_polarity"
HF_REVISION = "9d9c45c18f8c3cf1b23a3c27917b60cbf28f3289"
HF_TRAIN_FILE = "amazon_polarity/train-00000-of-00004.parquet"
HF_TEST_FILE = "amazon_polarity/test-00000-of-00001.parquet"
