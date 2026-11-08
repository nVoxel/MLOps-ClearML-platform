"""Publish a model and serve it on a ClearML Serving endpoint.

Engines:
  custom  scikit-learn pipeline run in the inference container
          (code: serving/sentiment_endpoint); default endpoint "sentiment",
          default model: best completed training run by validation F1
  triton  ONNX classifier on Triton Inference Server, TF-IDF in the inference
          container (code: serving/sentiment_triton); default endpoint
          "sentiment_triton", default model: latest ONNX export

Both upload their endpoint code together with a copy of sentiment/text.py,
so requests are cleaned exactly like the training data.

The serving service id is read from --serving-id, $CLEARML_SERVING_TASK_ID
or ~/.mlops-secrets/serving.env (written by deploy-clearml-serving.sh).
"""

import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from clearml import Model

from sentiment import config
from sentiment.serving.models import output_model_id, ranked_training_runs

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINES = {
    "custom": {"code": "sentiment_endpoint", "endpoint": "sentiment"},
    "triton": {"code": "sentiment_triton", "endpoint": "sentiment_triton"},
}
# Triton config.pbtxt: ONNX runtime, batches of up to 64 reviews, requests
# arriving within 2 ms of each other are batched together.
TRITON_AUX_CONFIG = [
    'platform="onnxruntime_onnx"',
    "max_batch_size=64",
    "dynamic_batching.max_queue_delay_microseconds=2000",
]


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


def default_model_id(engine: str) -> str:
    if engine == "custom":
        f1, task = ranked_training_runs()[0]
        model_id = output_model_id(task)
        print(f"best run: {task.name} ({task.id}), val F1 {f1:.4f}, model {model_id}")
        return model_id
    models = Model.query_models(project_name=config.PROJECT, tags=["onnx"], max_results=1)
    if not models:
        raise SystemExit("No ONNX model found; run sentiment/serving/export_onnx.py first")
    print(f"latest ONNX model: {models[0].name} ({models[0].id})")
    return models[0].id


def endpoint_package(engine: str, workdir: Path) -> Path:
    """Endpoint code + the shared text cleaning module, as one folder."""
    name = ENGINES[engine]["code"]
    target = workdir / name
    shutil.copytree(
        REPO_ROOT / "serving" / name, target, ignore=shutil.ignore_patterns("__pycache__")
    )
    shutil.copy2(REPO_ROOT / "sentiment" / "text.py", target / "text.py")
    return target


def clearml_serving(service_id: str, *args: str) -> None:
    cmd = ["clearml-serving", "--id", service_id, *args]
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=list(ENGINES), default="custom")
    parser.add_argument("--model-id", default="")
    parser.add_argument("--endpoint", default="")
    parser.add_argument("--serving-id", default="")
    args = parser.parse_args()

    service_id = serving_id(args.serving_id)
    endpoint = args.endpoint or ENGINES[args.engine]["endpoint"]
    model_id = args.model_id or default_model_id(args.engine)
    model = Model(model_id)
    if not model.published:
        model.publish()
        print(f"published model {model_id}")

    extra = []
    if args.engine == "triton":
        n_features = model.get_metadata("n_features")
        extra = [
            "--input-size", f"[{n_features}]", "--input-type", "float32",
            "--input-name", "features",
            "--output-size", "[1]", "--output-type", "float32", "--output-name", "p_positive",
            "--aux-config", *TRITON_AUX_CONFIG,
        ]  # fmt: skip

    with tempfile.TemporaryDirectory() as tmp:
        package = endpoint_package(args.engine, Path(tmp))
        clearml_serving(
            service_id,
            "model", "add",
            "--engine", args.engine,
            "--endpoint", endpoint,
            "--model-id", model_id,
            "--preprocess", str(package),
            *extra,
        )  # fmt: skip
    clearml_serving(service_id, "model", "list")


if __name__ == "__main__":
    main()
