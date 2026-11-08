"""Upload raw Amazon Reviews data to ClearML as a chain of dataset versions.

Each version 1.N adds one new batch file on top of its parent 1.(N-1), so a
version's local copy contains every batch up to and including N. A separate
holdout dataset, sampled from the source test split, is used for evaluation
by every experiment so their metrics are comparable.

Re-running is safe: versions that already exist are skipped.
"""

import argparse
from pathlib import Path

import pandas as pd
from clearml import Dataset
from huggingface_hub import hf_hub_download

from sentiment import config
from sentiment.data.io import find_version

LENGTH_BINS = [0, 25, 50, 75, 100, 150, 200, 1000]


def load_source(filename: str, cache_dir: Path) -> pd.DataFrame:
    path = hf_hub_download(
        repo_id=config.HF_REPO,
        filename=filename,
        repo_type="dataset",
        revision=config.HF_REVISION,
        cache_dir=cache_dir,
    )
    frame = pd.read_parquet(path).rename(columns={"content": "text"})
    return frame[["label", "title", "text"]]


def describe(dataset: Dataset, frame: pd.DataFrame, series: str) -> None:
    """Attach a preview table and distribution plots to the dataset version."""
    logger = dataset.get_logger()
    logger.report_table("Preview", series, table_plot=frame.head(10))

    names = {v: k for k, v in config.LABELS.items()}
    labels = frame["label"].map(names).value_counts().sort_index()
    logger.report_histogram(
        "Label distribution",
        series,
        values=labels.to_numpy(),
        xlabels=labels.index.tolist(),
        yaxis="reviews",
    )

    words = frame["text"].str.split().str.len()
    buckets = pd.cut(words, LENGTH_BINS).value_counts().sort_index()
    logger.report_histogram(
        "Review length, words",
        series,
        values=buckets.to_numpy(),
        xlabels=[str(b) for b in buckets.index],
        yaxis="reviews",
    )


def publish(
    name: str,
    version: str,
    frame: pd.DataFrame,
    file: Path,
    description: str,
    tags: list[str],
    parent: Dataset | None = None,
) -> Dataset:
    file.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(file, index=False)
    dataset = Dataset.create(
        dataset_name=name,
        dataset_project=config.PROJECT,
        dataset_version=version,
        dataset_tags=tags,
        parent_datasets=[parent] if parent else None,
        description=description,
    )
    dataset.add_files(path=file)
    describe(dataset, frame, file.stem)
    dataset.upload()
    dataset.finalize()
    print(f"Created {name} {version}: {dataset.id} ({len(frame)} rows)")
    return dataset


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batches", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=40_000)
    parser.add_argument("--holdout-size", type=int, default=20_000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--work-dir", type=Path, default=Path("data"))
    args = parser.parse_args()

    cache = args.work_dir / "hf-cache"

    train = load_source(config.HF_TRAIN_FILE, cache)
    train = train.sample(n=args.batches * args.batch_size, random_state=args.seed)
    train = train.reset_index(drop=True)

    parent = None
    for i in range(args.batches):
        version = f"1.{i}"
        existing = find_version(config.RAW_DATASET, version)
        if existing:
            print(f"Skip {config.RAW_DATASET} {version}: exists ({existing.id})")
            parent = existing
            continue
        batch = train.iloc[i * args.batch_size : (i + 1) * args.batch_size]
        parent = publish(
            name=config.RAW_DATASET,
            version=version,
            frame=batch,
            file=args.work_dir / "raw" / f"batch_{i:02d}.parquet",
            description=f"Amazon reviews, batches 0..{i} ({(i + 1) * args.batch_size} rows)",
            tags=["raw", f"batch-{i:02d}"],
            parent=parent,
        )

    holdout_version = "1.0"
    existing = find_version(config.HOLDOUT_DATASET, holdout_version)
    if existing:
        print(f"Skip {config.HOLDOUT_DATASET} {holdout_version}: exists ({existing.id})")
        return
    test = load_source(config.HF_TEST_FILE, cache)
    test = test.sample(n=args.holdout_size, random_state=args.seed).reset_index(drop=True)
    publish(
        name=config.HOLDOUT_DATASET,
        version=holdout_version,
        frame=test,
        file=args.work_dir / "holdout" / "holdout.parquet",
        description="Fixed evaluation set sampled from the source test split",
        tags=["holdout"],
    )


if __name__ == "__main__":
    main()
