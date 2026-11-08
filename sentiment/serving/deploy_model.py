"""Publish a trained model and serve it on the "sentiment" endpoint.

By default picks the completed training run with the best validation F1
(the same ranking as the comparison report), publishes its model and
registers it on ClearML Serving with the "custom" engine and the code in
serving/sentiment_endpoint (plus sentiment/text.py for identical cleaning).

The serving service id is read from --serving-id, $CLEARML_SERVING_TASK_ID
or ~/.mlops-secrets/serving.env (written by deploy-clearml-serving.sh).
"""

import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from clearml import Model, Task

from sentiment import config

REPO_ROOT = Path(__file__).resolve().parents[2]
ENDPOINT_CODE = REPO_ROOT / "serving" / "sentiment_endpoint"
ENDPOINT = "sentiment"


def serving_id(cli_value: str) -> str:
    if cli_value:
        return cli_value
    if os.environ.get("CLEARML_SERVING_TASK_ID"):
        return os.environ["CLEARML_SERVING_TASK_ID"]
    env_file = Path.home() / ".mlops-secrets" / "serving.env"
    for line in env_file.read_text().splitlines():
        if line.startswith("CLEARML_SERVING_TASK_ID="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("Serving service id not found")


def best_model_id() -> str:
    best, best_f1 = None, -1.0
    tasks = Task.get_tasks(
        project_name=config.PROJECT,
        task_filter={"type": ["training"], "status": ["completed"], "system_tags": ["-archived"]},
    )
    for task in tasks:
        f1 = task.get_last_scalar_metrics().get("val", {}).get("f1", {}).get("last")
        models = task.models["output"]
        if f1 is not None and models and f1 > best_f1:
            best, best_f1 = task, f1
    if best is None:
        raise SystemExit("No completed training run with a model found")
    model = best.models["output"][-1]
    print(f"best run: {best.name} ({best.id}), val F1 {best_f1:.4f}, model {model.id}")
    return model.id


def endpoint_package(workdir: Path) -> Path:
    """Endpoint code + the shared text cleaning module, as one folder."""
    target = workdir / "sentiment_endpoint"
    shutil.copytree(ENDPOINT_CODE, target, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(REPO_ROOT / "sentiment" / "text.py", target / "text.py")
    return target


def clearml_serving(service_id: str, *args: str) -> None:
    cmd = ["clearml-serving", "--id", service_id, *args]
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-id", default="", help="default: best run by validation F1")
    parser.add_argument("--serving-id", default="")
    parser.add_argument("--endpoint", default=ENDPOINT)
    args = parser.parse_args()

    service_id = serving_id(args.serving_id)
    model_id = args.model_id or best_model_id()
    model = Model(model_id)
    if not model.published:
        model.publish()
        print(f"published model {model_id}")

    with tempfile.TemporaryDirectory() as tmp:
        package = endpoint_package(Path(tmp))
        clearml_serving(
            service_id,
            "model",
            "add",
            "--engine",
            "custom",
            "--endpoint",
            args.endpoint,
            "--model-id",
            model_id,
            "--preprocess",
            str(package),
        )
    clearml_serving(service_id, "model", "list")


if __name__ == "__main__":
    main()
