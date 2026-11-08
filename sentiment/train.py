"""Train a TF-IDF sentiment classifier on a ClearML dataset version.

Everything the run depends on is a task parameter (dataset version, model
type, hyperparameters), so the task can be cloned in the ClearML UI, edited
and re-run on an agent. The holdout dataset is fixed, which keeps metrics
comparable across dataset versions and models.
"""

import argparse
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from clearml import OutputModel, Task
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    roc_auc_score,
)
from sklearn.naive_bayes import ComplementNB
from sklearn.pipeline import Pipeline

from sentiment import config
from sentiment.data.io import get_dataset, read_frame

DEFAULTS = {
    "dataset_name": config.RAW_DATASET,
    "dataset_version": "",  # empty = latest finalized version
    "holdout_version": "1.0",
    "model": "logreg",  # logreg | nb
    "max_features": 50_000,
    "ngram_max": 2,
    "min_df": 2,
    "C": 4.0,
    "alpha": 0.5,
    "seed": 42,
}


def to_corpus(frame: pd.DataFrame) -> pd.Series:
    return frame["title"].fillna("") + ". " + frame["text"].fillna("")


def build_model(params: dict) -> Pipeline:
    vectorizer = TfidfVectorizer(
        max_features=int(params["max_features"]),
        ngram_range=(1, int(params["ngram_max"])),
        min_df=int(params["min_df"]),
        sublinear_tf=True,
        strip_accents="unicode",
    )
    if params["model"] == "logreg":
        classifier = LogisticRegression(
            C=float(params["C"]), max_iter=1000, random_state=int(params["seed"])
        )
    elif params["model"] == "nb":
        classifier = ComplementNB(alpha=float(params["alpha"]))
    else:
        raise ValueError(f"Unknown model: {params['model']}")
    return Pipeline([("tfidf", vectorizer), ("clf", classifier)])


def report(task: Task, model: OutputModel, y_true, y_pred, y_score, texts: pd.Series) -> dict:
    logger = task.get_logger()
    names = list(config.LABELS)

    metrics = {
        "accuracy": accuracy_score(y_true, y_pred),
        "f1": f1_score(y_true, y_pred),
        "roc_auc": roc_auc_score(y_true, y_score),
    }
    for name, value in metrics.items():
        logger.report_single_value(name, float(value))
        logger.report_scalar("holdout", name, value=float(value), iteration=0)

    table = pd.DataFrame(
        classification_report(y_true, y_pred, target_names=names, output_dict=True)
    ).T.round(4)
    logger.report_table("Classification report", "holdout", table_plot=table)
    model.report_table("Classification report", "holdout", table_plot=table)

    matrix = confusion_matrix(y_true, y_pred)
    for target in (logger, model):
        target.report_confusion_matrix(
            "Confusion matrix", "holdout", matrix=matrix, xlabels=names, ylabels=names
        )

    samples = pd.DataFrame(
        {
            "text": texts.str.slice(0, 200),
            "true": pd.Series(y_true).map(dict(enumerate(names))).to_numpy(),
            "predicted": pd.Series(y_pred).map(dict(enumerate(names))).to_numpy(),
            "p_positive": np.round(y_score, 3),
        }
    )
    logger.report_table("Samples", "random", table_plot=samples.sample(20, random_state=0))
    wrong = samples[samples["true"] != samples["predicted"]]
    confident_wrong = wrong.assign(margin=(wrong["p_positive"] - 0.5).abs())
    logger.report_table(
        "Samples",
        "most confident errors",
        table_plot=confident_wrong.nlargest(20, "margin").drop(columns="margin"),
    )
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-name", default="train tfidf")
    for key, value in DEFAULTS.items():
        parser.add_argument(f"--{key}", type=type(value), default=value)

    # ClearML captures argparse arguments in the task's "Args" section; when a
    # cloned task runs on an agent, values edited in the UI replace these.
    args = parser.parse_args()
    task = Task.init(
        project_name=config.PROJECT,
        task_name=args.task_name,
        task_type=Task.TaskTypes.training,
        output_uri=True,
        reuse_last_task_id=False,
        # The model is registered explicitly below (with labels, tags and
        # metadata); stop ClearML from also auto-registering joblib.dump().
        auto_connect_frameworks={"scikit": False, "joblib": False},
    )
    params = {key: getattr(args, key) for key in DEFAULTS}

    train_ds = get_dataset(params["dataset_name"], params["dataset_version"], alias="train")
    holdout_ds = get_dataset(config.HOLDOUT_DATASET, params["holdout_version"], alias="holdout")
    train = read_frame(train_ds)
    holdout = read_frame(holdout_ds)
    task.add_tags([f"data-{train_ds.version}", params["model"]])
    print(f"train: {train_ds.name} {train_ds.version} ({len(train)} rows)")
    print(f"holdout: {holdout_ds.name} {holdout_ds.version} ({len(holdout)} rows)")

    pipeline = build_model(params)
    pipeline.fit(to_corpus(train), train["label"])

    holdout_text = to_corpus(holdout)
    y_pred = pipeline.predict(holdout_text)
    y_score = pipeline.predict_proba(holdout_text)[:, 1]

    model_path = Path("model.pkl")
    joblib.dump(pipeline, model_path, compress=3)
    output_model = OutputModel(
        task=task,
        name=f"tfidf-{params['model']}",
        framework="ScikitLearn",
        label_enumeration=config.LABELS,
        tags=[params["model"], f"data-{train_ds.version}"],
    )
    output_model.update_weights(weights_filename=str(model_path), auto_delete_file=False)

    metrics = report(task, output_model, holdout["label"].to_numpy(), y_pred, y_score, holdout_text)
    output_model.set_metadata("dataset_version", train_ds.version)
    for name, value in metrics.items():
        output_model.set_metadata(name, f"{value:.4f}")
    print({k: round(v, 4) for k, v in metrics.items()})


if __name__ == "__main__":
    main()
