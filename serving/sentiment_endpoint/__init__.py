"""ClearML Serving endpoint code for the sentiment model ("custom" engine).

The registration script uploads this folder together with a copy of
sentiment/text.py, so requests are cleaned exactly like the training data.

Request body:  {"text": "...", "title": "..."}          one review
               {"reviews": [{"text": ..., "title": ...}]}  a batch
Response:      {"predictions": [{"label", "label_name", "p_positive"}],
                "model_id": ..., "model_version": ...}
"""

from collections.abc import Callable
from typing import Any

import joblib

from .text import review_text

LABEL_NAMES = ["негативный", "позитивный"]
MAX_REVIEWS = 64


class Preprocess:
    def __init__(self):
        # Set by ClearML Serving after construction.
        self.model_endpoint = None
        self._model = None

    def load(self, local_file_name: str) -> Any:
        """Called once per model version with the downloaded model file."""
        self._model = joblib.load(local_file_name)
        return self._model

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
        state["batch"] = "reviews" in body
        if collect_custom_statistics_fn:
            words = [len(t.split()) for t in texts]
            collect_custom_statistics_fn({"review_words": sum(words) / len(words)})
        return texts

    def process(
        self,
        data: Any,
        state: dict,
        collect_custom_statistics_fn: Callable[[dict], None] | None = None,
    ) -> Any:
        return self._model.predict_proba(data)[:, 1]

    def postprocess(
        self,
        data: Any,
        state: dict,
        collect_custom_statistics_fn: Callable[[dict], None] | None = None,
    ) -> dict:
        predictions = []
        for p in data:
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
            "engine": "sklearn",
        }
