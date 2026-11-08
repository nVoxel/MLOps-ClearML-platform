"""Hyperparameter sweep: clone a training task with different Args and run
every clone on the agent ("default" queue), two at a time.

The base task is the latest completed training task, unless
--base-task-id is given. The sweep maximizes validation F1 ("val" / "f1");
the holdout score of the winners is reported for an unbiased comparison.

By default the optimizer controller runs in this process; --remote moves it
to the "services" queue so the sweep continues without this terminal.
"""

import argparse

from clearml import Task
from clearml.automation import DiscreteParameterRange, GridSearch, HyperParameterOptimizer

from sentiment import config

SEARCH_SPACE = [
    DiscreteParameterRange("Args/model", values=["logreg", "sgd", "nb"]),
    DiscreteParameterRange("Args/max_features", values=[20_000, 100_000]),
    DiscreteParameterRange("Args/ngram_max", values=[1, 2]),
]


def latest_training_task() -> str:
    tasks = Task.get_tasks(
        project_name=config.PROJECT,
        task_name="^(обучение|train) tfidf",
        task_filter={
            "status": ["completed"],
            "type": ["training"],
            "system_tags": ["-archived"],
            "order_by": ["-last_update"],
        },
    )
    if not tasks:
        raise SystemExit("No completed training task found; run sentiment/train.py first")
    return tasks[0].id


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-task-id", default="")
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--remote", action="store_true", help="run the controller on 'services'")
    args = parser.parse_args()

    task = Task.init(
        project_name=config.PROJECT,
        task_name="перебор гиперпараметров",
        task_type=Task.TaskTypes.optimizer,
        reuse_last_task_id=False,
    )
    if args.remote:
        task.execute_remotely(queue_name=config.SERVICES_QUEUE, exit_process=True)

    base_task_id = args.base_task_id or latest_training_task()
    print(f"base task: {base_task_id}")
    optimizer = HyperParameterOptimizer(
        base_task_id=base_task_id,
        hyper_parameters=SEARCH_SPACE,
        objective_metric_title="val",
        objective_metric_series="f1",
        objective_metric_sign="max",
        optimizer_class=GridSearch,
        execution_queue=config.DEFAULT_QUEUE,
        max_number_of_concurrent_tasks=args.concurrency,
        total_max_jobs=12,
        pool_period_min=0.25,
        # Keep the clones in the main project next to hand-run experiments.
        spawn_project=config.PROJECT,
    )
    optimizer.start()
    optimizer.wait()
    optimizer.stop()

    print("top experiments by validation F1:")
    for exp in optimizer.get_top_experiments(top_k=3):
        args_ = exp.get_parameters_as_dict().get("Args", {})
        scalars = exp.get_last_scalar_metrics()
        print(
            f"  {exp.id} model={args_.get('model')} max_features={args_.get('max_features')} "
            f"ngram_max={args_.get('ngram_max')} "
            f"val_f1={scalars['val']['f1']['last']:.4f} "
            f"holdout_f1={scalars['holdout']['f1']['last']:.4f}"
        )


if __name__ == "__main__":
    main()
