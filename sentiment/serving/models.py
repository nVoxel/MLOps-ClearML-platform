"""Finding trained models in ClearML."""

from clearml import Task

from sentiment import config


def ranked_training_runs() -> list[tuple[float, Task]]:
    """Completed training runs with a model, best validation F1 first."""
    tasks = Task.get_tasks(
        project_name=config.PROJECT,
        task_filter={"type": ["training"], "status": ["completed"], "system_tags": ["-archived"]},
    )
    ranked = []
    for task in tasks:
        f1 = task.get_last_scalar_metrics().get("val", {}).get("f1", {}).get("last")
        if f1 is not None and task.models["output"]:
            ranked.append((f1, task))
    if not ranked:
        raise SystemExit("No completed training run with a model found")
    return sorted(ranked, key=lambda item: item[0], reverse=True)


def output_model_id(task: Task) -> str:
    return task.models["output"][-1].id
