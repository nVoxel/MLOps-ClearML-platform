"""Create or refresh the model comparison report in ClearML Reports.

Collects every completed, non-archived training task of the project (hand
runs and sweep clones), ranks them by validation F1 and writes a Markdown
report with the leaderboard, the best configuration per model type and links
to each experiment. Run it after a sweep; re-running updates the same report.
"""

from datetime import UTC, datetime

import pandas as pd
from clearml import Task
from clearml.backend_api import Session

from sentiment import config

REPORT_NAME = "Сравнение моделей"
OLD_REPORT_NAMES = ["Model comparison"]  # renamed in place if found
COLUMNS = ["model", "data", "max_features", "ngram_max", "val_f1", "val_roc_auc"]
COLUMNS += ["holdout_accuracy", "holdout_f1", "holdout_roc_auc", "experiment"]


def collect(web: str) -> pd.DataFrame:
    tasks = Task.get_tasks(
        project_name=config.PROJECT,
        task_filter={
            "type": ["training"],
            "status": ["completed"],
            "system_tags": ["-archived"],
        },
    )
    rows = []
    for t in tasks:
        scalars = t.get_last_scalar_metrics()
        if "val" not in scalars or "holdout" not in scalars:
            continue  # runs from before validation metrics were logged
        args = t.get_parameters_as_dict().get("Args", {})
        url = f"{web}/projects/{t.project}/experiments/{t.id}/output/execution"
        rows.append(
            {
                "model": args.get("model"),
                "data": next((tag[5:] for tag in t.get_tags() if tag.startswith("data-")), ""),
                "max_features": int(args.get("max_features", 0)),
                "ngram_max": int(args.get("ngram_max", 0)),
                "val_f1": scalars["val"]["f1"]["last"],
                "val_roc_auc": scalars["val"]["roc_auc"]["last"],
                "holdout_accuracy": scalars["holdout"]["accuracy"]["last"],
                "holdout_f1": scalars["holdout"]["f1"]["last"],
                "holdout_roc_auc": scalars["holdout"]["roc_auc"]["last"],
                "experiment": f"[{t.name}]({url})",
            }
        )
    frame = pd.DataFrame(rows, columns=COLUMNS)
    return frame.sort_values("val_f1", ascending=False).reset_index(drop=True)


# Column headers as shown in the (Russian) report.
HEADERS = {
    "model": "модель",
    "data": "версия данных",
    "max_features": "max_features",
    "ngram_max": "ngram_max",
    "val_f1": "F1 (val)",
    "val_roc_auc": "ROC AUC (val)",
    "holdout_accuracy": "accuracy (holdout)",
    "holdout_f1": "F1 (holdout)",
    "holdout_roc_auc": "ROC AUC (holdout)",
    "experiment": "эксперимент",
}


def render(frame: pd.DataFrame) -> str:
    metrics = [c for c in COLUMNS if c.startswith(("val_", "holdout_"))]
    shown = frame.copy()
    shown[metrics] = shown[metrics].round(4)
    best = frame.iloc[0]
    per_model = shown.loc[frame.groupby("model")["val_f1"].idxmax()].sort_values(
        "val_f1", ascending=False
    )
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    return "\n".join(
        [
            "# Анализ тональности отзывов Amazon: сравнение моделей",
            "",
            f"Сформирован {now} по {len(frame)} завершённым запускам обучения.",
            "",
            "**Постановка.** Признаки TF-IDF по очищенному тексту отзыва "
            "(`sentiment.text.review_text`), обучение на `train.parquet` версии "
            f"датасета `{config.PREPARED_DATASET}`. Модели ранжируются по F1 на "
            "валидационной выборке; итоговая сравнимая оценка — на фиксированной "
            "отложенной выборке `amazon-reviews-holdout`.",
            "",
            "## Лучшая конфигурация",
            "",
            f"- модель: **{best['model']}**, версия данных {best['data']}, "
            f"max_features {best['max_features']}, ngram_max {best['ngram_max']}",
            f"- F1 на validation **{best['val_f1']:.4f}**, F1 на holdout "
            f"**{best['holdout_f1']:.4f}**, ROC AUC на holdout {best['holdout_roc_auc']:.4f}",
            f"- эксперимент: {best['experiment']}",
            "",
            "## Лучший запуск для каждого типа модели",
            "",
            per_model.rename(columns=HEADERS).to_markdown(index=False),
            "",
            "## Все запуски",
            "",
            shown.rename(columns=HEADERS).to_markdown(index=False),
            "",
            "Модели: `logreg` — логистическая регрессия, `sgd` — линейная модель, "
            "обучаемая стохастическим градиентным спуском по эпохам, `nb` — "
            "complement naive Bayes. `max_features` — размер словаря TF-IDF, "
            "`ngram_max` — максимальная длина n-грамм (2 = слова и пары слов).",
            "",
        ]
    )


def main() -> None:
    session = Session()
    web = session.get_app_server_host().rstrip("/")
    frame = collect(web)
    if frame.empty:
        raise SystemExit("No training runs with validation metrics found")
    markdown = render(frame)

    project_id = Task.get_project_id(config.PROJECT)
    existing = []
    for name in [REPORT_NAME, *OLD_REPORT_NAMES]:
        existing = session.send_request(
            "reports", "get_all_ex", json={"name": f"^{name}$", "only_fields": ["id"]}
        ).json()["data"]["tasks"]
        if existing:
            break
    if existing:
        report_id = existing[0]["id"]
        session.send_request("reports", "update", json={"task": report_id, "name": REPORT_NAME})
    else:
        response = session.send_request(
            "reports", "create", json={"name": REPORT_NAME, "project": project_id}
        ).json()
        report_id = response["data"]["id"]
    # "report" on create is only a template; the content is set by update.
    response = session.send_request(
        "reports", "update", json={"task": report_id, "report": markdown}
    ).json()
    if response["meta"]["result_code"] != 200:
        raise SystemExit(f"Report update failed: {response['meta']['result_msg']}")
    print(f"Report: {web}/reports/{project_id}/{report_id}")
    print(frame.head(5).drop(columns="experiment").round(4).to_string(index=False))


if __name__ == "__main__":
    main()
