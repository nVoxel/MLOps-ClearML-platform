"""Reading ClearML dataset versions into pandas."""

from pathlib import Path

import pandas as pd
from clearml import Dataset

from sentiment import config


def find_version(name: str, version: str) -> Dataset | None:
    """Return a finalized dataset version, or None if it does not exist yet."""
    try:
        return Dataset.get(
            dataset_project=config.PROJECT,
            dataset_name=name,
            dataset_version=version,
            only_completed=True,
        )
    except ValueError:
        return None


def get_dataset(name: str, version: str | None = None, alias: str | None = None) -> Dataset:
    """Fetch a dataset version (latest when version is empty) and register it on the task."""
    return Dataset.get(
        dataset_project=config.PROJECT,
        dataset_name=name,
        dataset_version=version or None,
        only_completed=True,
        alias=alias,
    )


def read_file(dataset: Dataset, name: str) -> pd.DataFrame:
    """Read one parquet file (e.g. "train.parquet") of a dataset version."""
    path = Path(dataset.get_local_copy()) / name
    if not path.is_file():
        raise FileNotFoundError(f"{name} not found in dataset {dataset.id}")
    return pd.read_parquet(path)


def read_frame(dataset: Dataset) -> pd.DataFrame:
    """Concatenate every parquet file of a dataset version, parents included."""
    root = Path(dataset.get_local_copy())
    files = sorted(root.rglob("*.parquet"))
    if not files:
        raise FileNotFoundError(f"No parquet files in dataset {dataset.id}")
    return pd.concat((pd.read_parquet(f) for f in files), ignore_index=True)
