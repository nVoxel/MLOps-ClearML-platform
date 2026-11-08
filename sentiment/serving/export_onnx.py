"""Export a trained classifier to ONNX for Triton Inference Server.

The TF-IDF step stays in Python (the serving preprocess code), because
clearml-serving's Triton client only sends numeric tensors. What runs in
Triton is the linear part of the model:

    p_positive = sigmoid(features @ W + b)       features: float32 [N, F]

which is exactly predict_proba[:, 1] of LogisticRegression / SGDClassifier
(log loss), and of ComplementNB with W = log_prob[1] - log_prob[0], b = 0.

Runs as a ClearML task: checks parity against scikit-learn on the holdout
set with onnxruntime and registers the ONNX file as a new model whose
metadata points back to the source scikit-learn model (the serving
preprocess code downloads its vectorizer from there).
"""

import argparse
from pathlib import Path

import joblib
import numpy as np
import onnx
import onnxruntime as ort
import pandas as pd
from clearml import InputModel, OutputModel, Task
from onnx import TensorProto, helper, numpy_helper

from sentiment import config
from sentiment.data.io import get_dataset, read_frame
from sentiment.serving.models import output_model_id, ranked_training_runs
from sentiment.text import review_text

REPO_ROOT = Path(__file__).resolve().parents[2]
INPUT_NAME = "features"
OUTPUT_NAME = "p_positive"
# Triton in clearml-serving-triton ships onnxruntime 1.12: IR <= 8, opset <= 17.
IR_VERSION = 8
OPSET = 13


def linear_weights(clf) -> tuple[np.ndarray, float]:
    if hasattr(clf, "coef_"):
        return clf.coef_[0].astype(np.float32), float(clf.intercept_[0])
    if hasattr(clf, "feature_log_prob_"):  # ComplementNB
        w = clf.feature_log_prob_[1] - clf.feature_log_prob_[0]
        return w.astype(np.float32), 0.0
    raise ValueError(f"Cannot export {type(clf).__name__}: not a linear model")


def build_onnx(weights: np.ndarray, bias: float) -> onnx.ModelProto:
    n_features = weights.shape[0]
    graph = helper.make_graph(
        nodes=[
            helper.make_node("MatMul", [INPUT_NAME, "W"], ["logit_raw"]),
            helper.make_node("Add", ["logit_raw", "b"], ["logit"]),
            helper.make_node("Sigmoid", ["logit"], [OUTPUT_NAME]),
        ],
        name="tfidf_linear_classifier",
        inputs=[helper.make_tensor_value_info(INPUT_NAME, TensorProto.FLOAT, ["N", n_features])],
        outputs=[helper.make_tensor_value_info(OUTPUT_NAME, TensorProto.FLOAT, ["N", 1])],
        initializer=[
            numpy_helper.from_array(weights.reshape(n_features, 1), "W"),
            numpy_helper.from_array(np.array([bias], dtype=np.float32), "b"),
        ],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", OPSET)])
    model.ir_version = IR_VERSION
    model.producer_name = "sentiment.serving.export_onnx"
    onnx.checker.check_model(model)
    return model


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-id", default="", help="scikit-learn model to export")
    parser.add_argument("--task-id", default="", help="or: training task whose model to export")
    args = parser.parse_args()

    Task.force_requirements_env_freeze(requirements_file=str(REPO_ROOT / "requirements.txt"))
    task = Task.init(
        project_name=config.PROJECT,
        task_name="экспорт модели в ONNX",
        task_type=Task.TaskTypes.custom,
        output_uri=True,
        reuse_last_task_id=False,
        auto_connect_frameworks=False,
    )
    if args.model_id:
        source_id = args.model_id
    elif args.task_id:
        source_id = output_model_id(Task.get_task(task_id=args.task_id))
    else:
        source_id = output_model_id(ranked_training_runs()[0][1])

    source = InputModel(source_id)
    task.connect(source, name="source_model")
    pipeline = joblib.load(source.get_local_copy())
    vectorizer, clf = pipeline.named_steps["tfidf"], pipeline.named_steps["clf"]
    weights, bias = linear_weights(clf)
    model = build_onnx(weights, bias)
    # Registered as a folder: clearml-serving copies a folder into Triton's
    # model directory as is, but renames a single file to model.bin, which
    # the ONNX runtime backend does not look for.
    package = Path("onnx_model")
    package.mkdir(exist_ok=True)
    path = package / "model.onnx"
    onnx.save(model, path)
    print(f"source {source.name} ({source_id}): {weights.shape[0]} features -> {path}")

    # Parity: ONNX vs scikit-learn on the holdout set.
    holdout = read_frame(get_dataset(config.HOLDOUT_DATASET, "1.0", alias="holdout"))
    texts = [review_text(t, b) for t, b in zip(holdout["title"], holdout["text"], strict=True)]
    features = vectorizer.transform(texts)
    expected = pipeline.named_steps["clf"].predict_proba(features)[:, 1]
    session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    got = np.concatenate(
        [
            session.run(
                [OUTPUT_NAME], {INPUT_NAME: features[i : i + 512].toarray().astype(np.float32)}
            )[0][:, 0]
            for i in range(0, features.shape[0], 512)
        ]
    )
    max_diff = float(np.abs(got - expected).max())
    agree = float(((got >= 0.5) == (expected >= 0.5)).mean())
    logger = task.get_logger()
    logger.report_single_value("max_abs_diff_p_positive", max_diff)
    logger.report_single_value("label_agreement", agree)
    logger.report_table(
        "Сверка ONNX и scikit-learn (holdout)",
        "итог",
        table_plot=pd.DataFrame(
            {
                "показатель": ["отзывов", "макс. |Δp|", "совпадение меток"],
                "значение": [len(texts), f"{max_diff:.2e}", f"{agree:.4%}"],
            }
        ),
    )
    print(f"parity: max |dp| = {max_diff:.2e}, label agreement = {agree:.4%}")
    if max_diff > 1e-4 or agree < 0.9999:
        raise SystemExit("ONNX export does not match scikit-learn")

    output = OutputModel(
        task=task,
        name=f"{source.name}-onnx",
        framework="ONNX",
        label_enumeration=config.LABELS,
        tags=["onnx", "triton", *source.tags],
    )
    output.update_weights_package(weights_path=str(package), auto_delete_file=False)
    output.set_metadata("source_model_id", source_id)
    output.set_metadata("n_features", str(weights.shape[0]))
    output.set_metadata("input", f"{INPUT_NAME}: float32 [N, {weights.shape[0]}] TF-IDF")
    output.set_metadata("output", f"{OUTPUT_NAME}: float32 [N, 1]")
    output.set_metadata("max_abs_diff_vs_sklearn", f"{max_diff:.2e}")
    print(f"registered ONNX model {output.id}")


if __name__ == "__main__":
    main()
