"""ClearML Serving endpoint code for the ONNX classifier on Triton ("triton" engine).

preprocess   clean the text (shared sentiment/text.py) and turn it into the
             TF-IDF feature matrix the ONNX model expects; the vectorizer is
             taken from the scikit-learn model the ONNX file was exported from
             (ONNX model metadata "source_model_id"), cached per model id
Triton       p_positive = sigmoid(features @ W + b), dynamic batching
postprocess  same response format as the scikit-learn endpoint
"""

import threading
from collections.abc import Callable
from typing import Any

import joblib
import numpy as np
from clearml import Model

from .text import review_text

LABEL_NAMES = ["негативный", "позитивный"]
MAX_REVIEWS = 64


class Preprocess:
    def __init__(self):
        self.model_endpoint = None  # set by ClearML Serving
        self._vectorizers = {}
        self._lock = threading.Lock()

    def _vectorizer(self):
        model_id = self.model_endpoint.model_id
        with self._lock:
            if model_id not in self._vectorizers:
                source_id = Model(model_id).get_metadata("source_model_id")
                pipeline = joblib.load(Model(source_id).get_local_copy())
                self._vectorizers[model_id] = pipeline.named_steps["tfidf"]
            return self._vectorizers[model_id]

    def preprocess(
        self,
        body: dict,
        state: dict,
        collect_custom_statistics_fn: Callable[[dict], None] | None = None,
    ) -> Any:
        if "reviews" in body:
            reviews = body["reviews"]
        elif "text" in body:
            reviews = [body]
        else:
            raise ValueError('expected {"text": ...} or {"reviews": [...]}')
        if not 0 < len(reviews) <= MAX_REVIEWS:
            raise ValueError(f"send between 1 and {MAX_REVIEWS} reviews")

        texts = [review_text(r.get("title", ""), r.get("text", "")) for r in reviews]
        if not any(texts):
            raise ValueError("review text is empty after cleaning")
        if collect_custom_statistics_fn:
            words = [len(t.split()) for t in texts]
            collect_custom_statistics_fn({"review_words": sum(words) / len(words)})
        return self._vectorizer().transform(texts).toarray().astype(np.float32)

    def postprocess(
        self,
        data: Any,
        state: dict,
        collect_custom_statistics_fn: Callable[[dict], None] | None = None,
    ) -> dict:
        predictions = []
        for p in np.asarray(data, dtype=np.float32).reshape(-1):
            label = int(p >= 0.5)
            predictions.append(
                {"label": label, "label_name": LABEL_NAMES[label], "p_positive": round(float(p), 4)}
            )
        if collect_custom_statistics_fn:
            mean_p = sum(x["p_positive"] for x in predictions) / len(predictions)
            share = sum(x["label"] for x in predictions) / len(predictions)
            collect_custom_statistics_fn({"p_positive": mean_p, "positive_share": share})
        endpoint = self.model_endpoint
        return {
            "predictions": predictions,
            "model_id": getattr(endpoint, "model_id", None),
            "model_version": getattr(endpoint, "version", None),
            "engine": "triton",
        }
