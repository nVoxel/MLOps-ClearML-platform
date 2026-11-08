"""Train a TF-IDF sentiment classifier on a prepared ClearML dataset version.

Every setting is a command-line argument, which ClearML stores in the task's
"Args" section. To run an experiment on the agent, either pass --remote, or
clone a finished task in the UI, edit its Args and enqueue it to "default".

Data: train.parquet / val.parquet from a version of amazon-reviews-prepared
(output of the data preparation pipeline) for fitting and model selection,
and the fixed holdout dataset for the final, comparable score.

Logged to ClearML: parameters, dataset versions used, per-epoch curves (sgd),
validation and holdout metrics, classification report, confusion matrix,
ROC curve, most informative words, sample predictions, the most confident
errors, and the fitted scikit-learn pipeline as a model.
"""

import argparse
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from clearml import Logger, OutputModel, Task
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression, SGDClassifier
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    log_loss,
    precision_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)
from sklearn.naive_bayes import ComplementNB
from sklearn.pipeline import Pipeline

from sentiment import config
from sentiment.data.io import get_dataset, read_file, read_frame
from sentiment.text import review_text

REPO_ROOT = Path(__file__).resolve().parents[1]
NAMES = config.LABEL_NAMES  # index == label id

DEFAULTS = {
    "dataset_name": config.PREPARED_DATASET,
    "dataset_version": "",  # empty = latest finalized version
    "holdout_version": "1.0",
    "model": "logreg",  # logreg | nb | sgd
    "max_features": 50_000,
    "ngram_max": 2,
    "min_df": 2,
    "C": 4.0,  # logreg: inverse regularization strength
    "alpha": 0.5,  # nb: smoothing
    "sgd_alpha": 1e-5,  # sgd: L2 regularization
    "epochs": 15,  # sgd: passes over the training set
    "seed": 42,
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-name", default="обучение tfidf")
    parser.add_argument("--remote", action="store_true", help="enqueue and run on the agent")
    parser.add_argument("--queue", default=config.DEFAULT_QUEUE)
    for key, value in DEFAULTS.items():
        parser.add_argument(f"--{key}", type=type(value), default=value)
    return parser.parse_args()


def make_classifier(params: dict):
    seed = int(params["seed"])
    if params["model"] == "logreg":
        return LogisticRegression(C=float(params["C"]), max_iter=1000, random_state=seed)
    if params["model"] == "nb":
        return ComplementNB(alpha=float(params["alpha"]))
    if params["model"] == "sgd":
        return SGDClassifier(loss="log_loss", alpha=float(params["sgd_alpha"]), random_state=seed)
    raise ValueError(f"Unknown model: {params['model']}")


def fit_sgd(clf: SGDClassifier, x_train, y_train, x_val, y_val, epochs: int, seed: int, logger):
    """Epoch-by-epoch training so loss and accuracy curves can be plotted."""
    rng = np.random.default_rng(seed)
    classes = np.array(sorted(config.LABELS.values()))
    for epoch in range(1, epochs + 1):
        order = rng.permutation(x_train.shape[0])
        clf.partial_fit(x_train[order], y_train[order], classes=classes)
        for split, x, y in (("train", x_train, y_train), ("val", x_val, y_val)):
            proba = clf.predict_proba(x)[:, 1]
            logger.report_scalar("loss", split, value=log_loss(y, proba), iteration=epoch)
            acc = accuracy_score(y, proba >= 0.5)
            logger.report_scalar("accuracy по эпохам", split, value=acc, iteration=epoch)


def evaluate(y_true, y_score) -> dict:
    y_pred = (y_score >= 0.5).astype(int)
    return {
        "accuracy": accuracy_score(y_true, y_pred),
        "f1": f1_score(y_true, y_pred),
        "precision": precision_score(y_true, y_pred),
        "recall": recall_score(y_true, y_pred),
        "roc_auc": roc_auc_score(y_true, y_score),
        "log_loss": log_loss(y_true, y_score),
    }


def report_metrics(logger: Logger, split: str, metrics: dict) -> None:
    for name, value in metrics.items():
        # Scalar "split/name" is what the UI compares and the sweep optimizes.
        logger.report_scalar(split, name, value=float(value), iteration=0)
        logger.report_single_value(f"{split}_{name}", float(value))


def report_plots(logger: Logger, model: OutputModel, y_true, y_score) -> None:
    y_pred = (y_score >= 0.5).astype(int)
    table = pd.DataFrame(
        classification_report(y_true, y_pred, target_names=NAMES, output_dict=True)
    ).T.round(4)
    matrix = confusion_matrix(y_true, y_pred)
    for target in (logger, model):
        target.report_table("Отчёт классификации", "holdout", table_plot=table)
        target.report_confusion_matrix(
            "Матрица ошибок",
            "holdout",
            matrix=matrix,
            xaxis="предсказание",
            yaxis="истинная метка",
            xlabels=NAMES,
            ylabels=NAMES,
        )

    fpr, tpr, _ = roc_curve(y_true, y_score)
    step = max(1, len(fpr) // 500)  # keep the plot light
    logger.report_scatter2d(
        "ROC-кривая",
        "holdout",
        scatter=np.column_stack([fpr[::step], tpr[::step]]),
        xaxis="доля ложноположительных (FPR)",
        yaxis="доля истинноположительных (TPR)",
        mode="lines",
    )


def report_top_words(logger: Logger, vectorizer: TfidfVectorizer, clf, k: int = 25) -> None:
    """Words that push predictions hardest towards each class."""
    if hasattr(clf, "coef_"):
        weights = clf.coef_[0]
    else:  # ComplementNB scores classes by X @ feature_log_prob_.T
        weights = clf.feature_log_prob_[1] - clf.feature_log_prob_[0]
    vocab = vectorizer.get_feature_names_out()
    order = np.argsort(weights)
    table = pd.DataFrame(
        {
            "негативное слово": vocab[order[:k]],
            "вес (нег.)": weights[order[:k]].round(3),
            "позитивное слово": vocab[order[::-1][:k]],
            "вес (поз.)": weights[order[::-1][:k]].round(3),
        }
    )
    logger.report_table("Наиболее информативные слова", f"топ-{k}", table_plot=table)


def report_samples(logger: Logger, texts: pd.Series, y_true, y_score) -> None:
    samples = pd.DataFrame(
        {
            "отзыв": texts.str.slice(0, 200).to_numpy(),
            "истинная метка": np.array(NAMES)[y_true],
            "предсказание": np.array(NAMES)[(y_score >= 0.5).astype(int)],
            "P(позитивный)": np.round(y_score, 3),
        }
    )
    title = "Примеры предсказаний (holdout)"
    logger.report_table(title, "случайные", table_plot=samples.sample(20, random_state=0))
    wrong = samples[samples["истинная метка"] != samples["предсказание"]]
    margin = (wrong["P(позитивный)"] - 0.5).abs()
    logger.report_table(
        title, "самые уверенные ошибки", table_plot=wrong.loc[margin.nlargest(20).index]
    )


def main() -> None:
    args = parse_args()
    params = {key: getattr(args, key) for key in DEFAULTS}

    # Agent task pods install exactly the versions locked in uv.lock.
    Task.force_requirements_env_freeze(requirements_file=str(REPO_ROOT / "requirements.txt"))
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
    if args.remote:
        # Stops here locally; the agent re-runs the script from the start.
        task.execute_remotely(queue_name=args.queue, exit_process=True)

    logger = task.get_logger()
    data = get_dataset(params["dataset_name"], params["dataset_version"], alias="train")
    holdout_ds = get_dataset(config.HOLDOUT_DATASET, params["holdout_version"], alias="holdout")
    train = read_file(data, "train.parquet")
    val = read_file(data, "val.parquet")
    holdout = read_frame(holdout_ds)
    holdout_text = pd.Series(
        [review_text(t, b) for t, b in zip(holdout["title"], holdout["text"], strict=True)]
    )
    task.add_tags([params["model"], f"data-{data.version}"])
    print(f"data: {data.name} {data.version}: train {len(train)}, val {len(val)}")
    print(f"holdout: {holdout_ds.name} {holdout_ds.version}: {len(holdout)}")

    vectorizer = TfidfVectorizer(
        max_features=int(params["max_features"]),
        ngram_range=(1, int(params["ngram_max"])),
        min_df=int(params["min_df"]),
        sublinear_tf=True,
    )
    x_train = vectorizer.fit_transform(train["review"])
    x_val = vectorizer.transform(val["review"])
    x_hold = vectorizer.transform(holdout_text)
    y_train = train["label"].to_numpy()
    y_val = val["label"].to_numpy()
    y_hold = holdout["label"].to_numpy()

    clf = make_classifier(params)
    if params["model"] == "sgd":
        fit_sgd(clf, x_train, y_train, x_val, y_val, int(params["epochs"]), params["seed"], logger)
    else:
        clf.fit(x_train, y_train)

    pipeline = Pipeline([("tfidf", vectorizer), ("clf", clf)])
    val_metrics = evaluate(y_val, clf.predict_proba(x_val)[:, 1])
    hold_score = clf.predict_proba(x_hold)[:, 1]
    hold_metrics = evaluate(y_hold, hold_score)
    report_metrics(logger, "val", val_metrics)
    report_metrics(logger, "holdout", hold_metrics)

    model_path = Path("model.pkl")
    joblib.dump(pipeline, model_path, compress=3)
    output_model = OutputModel(
        task=task,
        name=f"tfidf-{params['model']}",
        framework="ScikitLearn",
        label_enumeration=config.LABELS,
        tags=[params["model"], f"data-{data.version}"],
    )
    output_model.update_weights(weights_filename=str(model_path), auto_delete_file=False)
    output_model.set_metadata("input", "очищенный текст отзыва (sentiment.text.review_text)")
    output_model.set_metadata("dataset", f"{data.name} {data.version}")
    for name, value in hold_metrics.items():
        output_model.set_metadata(f"holdout_{name}", f"{value:.4f}")

    report_plots(logger, output_model, y_hold, hold_score)
    report_top_words(logger, vectorizer, clf)
    report_samples(logger, holdout_text, y_hold, hold_score)
    print("val:", {k: round(v, 4) for k, v in val_metrics.items()})
    print("holdout:", {k: round(v, 4) for k, v in hold_metrics.items()})


if __name__ == "__main__":
    main()
