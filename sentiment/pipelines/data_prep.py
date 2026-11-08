"""Data preparation pipeline: raw dataset version -> prepared dataset version.

Steps (each runs as its own task / pod on the ClearML agent):

1. clean     validate the raw data, build the model input text (cleaned title +
             body), drop duplicates and near-empty reviews
2. split     stratified train / validation split
3. publish   store train.parquet + val.parquet as a new version of the
             prepared dataset, linked to the raw version it came from

The controller runs on the "services" queue and the steps on "default".
Use --local to run the controller and every step in this process instead.
"""

import argparse

from clearml import PipelineController

from sentiment import config
from sentiment.pipelines.common import repo_ref, requirements


def clean(raw_dataset_name: str, raw_dataset_version: str, min_words: int):
    import pandas as pd
    from clearml import Task

    from sentiment import config
    from sentiment.data.io import get_dataset, read_frame
    from sentiment.text import review_text

    raw = get_dataset(raw_dataset_name, raw_dataset_version, alias="raw")
    frame = read_frame(raw)

    missing = {"label", "title", "text"} - set(frame.columns)
    if missing:
        raise ValueError(f"Raw data is missing columns: {sorted(missing)}")
    unknown = set(frame["label"].unique()) - set(config.LABELS.values())
    if unknown:
        raise ValueError(f"Raw data has unknown labels: {sorted(unknown)}")

    stats = {"raw_rows": len(frame)}
    pairs = zip(frame["title"], frame["text"], strict=True)
    frame = frame.assign(review=[review_text(title, body) for title, body in pairs])

    before = len(frame)
    frame = frame.drop_duplicates(subset="review")
    stats["duplicates_removed"] = before - len(frame)

    before = len(frame)
    frame = frame[frame["review"].str.split().str.len() >= int(min_words)]
    stats["too_short_removed"] = before - len(frame)
    stats["clean_rows"] = len(frame)

    logger = Task.current_task().get_logger()
    logger.report_table("Cleaning", "row counts", table_plot=pd.DataFrame([stats]).T)
    logger.report_table(
        "Cleaning",
        "examples",
        table_plot=frame[["title", "text", "review"]].head(10).map(lambda s: s[:150]),
    )
    return frame[["review", "label"]].reset_index(drop=True), stats, raw.id, raw.version


def split(frame, val_size: float, seed: int):
    import pandas as pd
    from clearml import Task
    from sklearn.model_selection import train_test_split

    train, val = train_test_split(
        frame, test_size=float(val_size), stratify=frame["label"], random_state=int(seed)
    )
    balance = pd.DataFrame(
        {
            "train": train["label"].value_counts(normalize=True).round(4),
            "val": val["label"].value_counts(normalize=True).round(4),
        }
    )
    Task.current_task().get_logger().report_table(
        "Split", "label share", table_plot=balance.rename_axis("label").reset_index()
    )
    return train.reset_index(drop=True), val.reset_index(drop=True)


def publish(train, val, stats: dict, raw_id: str, raw_version: str, val_size: float, seed: int):
    import tempfile
    from pathlib import Path

    import pandas as pd
    from clearml import Dataset

    from sentiment import config
    from sentiment.data.io import find_version

    # Prepared version mirrors the raw version; re-runs get a numeric suffix.
    version, n = raw_version, 0
    while find_version(config.PREPARED_DATASET, version):
        n += 1
        version = f"{raw_version}.{n}"

    dataset = Dataset.create(
        dataset_name=config.PREPARED_DATASET,
        dataset_project=config.PROJECT,
        dataset_version=version,
        dataset_tags=["prepared", f"raw-{raw_version}"],
        description=f"Cleaned and split from {config.RAW_DATASET} {raw_version} ({raw_id})",
    )
    folder = Path(tempfile.mkdtemp())
    train.to_parquet(folder / "train.parquet", index=False)
    val.to_parquet(folder / "val.parquet", index=False)
    dataset.add_files(path=folder)

    metadata = {
        **stats,
        "train_rows": len(train),
        "val_rows": len(val),
        "val_size": float(val_size),
        "seed": int(seed),
        "raw_dataset_id": raw_id,
        "raw_dataset_version": raw_version,
    }
    dataset.set_metadata(pd.DataFrame([metadata]).T.rename(columns={0: "value"}).astype(str))
    logger = dataset.get_logger()
    logger.report_table("Preview", "train", table_plot=train.head(10))
    logger.report_table("Lineage", "source", table_plot=pd.DataFrame([metadata]).T)
    dataset.upload()
    dataset.finalize()
    print(f"Created {config.PREPARED_DATASET} {version}: {dataset.id}")
    return dataset.id


def build(raw_version: str = "") -> PipelineController:
    pipe = PipelineController(
        name="data preparation",
        project=config.PROJECT,
        version="1.0.0",
        add_pipeline_tags=True,
    )
    pipe.set_default_execution_queue(config.DEFAULT_QUEUE)
    pipe.add_parameter("raw_dataset_name", config.RAW_DATASET, "Raw dataset to prepare")
    pipe.add_parameter("raw_dataset_version", raw_version, "Raw version (empty = latest)")
    pipe.add_parameter("min_words", 3, "Drop reviews shorter than this", param_type="int")
    pipe.add_parameter("val_size", 0.1, "Validation share", param_type="float")
    pipe.add_parameter("seed", 42, "Random seed", param_type="int")

    # Steps import this repository's package, so each runs inside a clone of
    # the repo at the current commit, with the pinned requirements installed.
    common = {**repo_ref(), "packages": requirements(), "cache_executed_step": False}
    pipe.add_function_step(
        name="clean",
        function=clean,
        function_kwargs={
            "raw_dataset_name": "${pipeline.raw_dataset_name}",
            "raw_dataset_version": "${pipeline.raw_dataset_version}",
            "min_words": "${pipeline.min_words}",
        },
        function_return=["frame", "stats", "raw_id", "raw_version"],
        task_type="data_processing",
        **common,
    )
    pipe.add_function_step(
        name="split",
        function=split,
        parents=["clean"],
        function_kwargs={
            "frame": "${clean.frame}",
            "val_size": "${pipeline.val_size}",
            "seed": "${pipeline.seed}",
        },
        function_return=["train", "val"],
        task_type="data_processing",
        **common,
    )
    pipe.add_function_step(
        name="publish",
        function=publish,
        parents=["split"],
        function_kwargs={
            "train": "${split.train}",
            "val": "${split.val}",
            "stats": "${clean.stats}",
            "raw_id": "${clean.raw_id}",
            "raw_version": "${clean.raw_version}",
            "val_size": "${pipeline.val_size}",
            "seed": "${pipeline.seed}",
        },
        function_return=["prepared_dataset_id"],
        task_type="data_processing",
        **common,
    )
    return pipe


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help="run everything in this process")
    parser.add_argument("--raw-version", default="", help="raw dataset version (default: latest)")
    args = parser.parse_args()

    pipe = build(raw_version=args.raw_version)
    if args.local:
        pipe.start_locally(run_pipeline_steps_locally=True)
    else:
        pipe.start(queue=config.SERVICES_QUEUE)


if __name__ == "__main__":
    main()
