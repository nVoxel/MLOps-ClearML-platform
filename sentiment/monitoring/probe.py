"""Production monitoring probes for the sentiment endpoints.

quality  one-shot (Kubernetes CronJob): send a random labeled sample of the
         holdout set to each given endpoint in batches, measure accuracy and F1 per
         serving engine and model that answered, push the results to the
         Prometheus Pushgateway. Labels never reach production traffic, so this
         is how model quality is measured after deployment.
load     long-running (Deployment): steady synthetic traffic to an endpoint
         with client-side metrics (status, latency per engine) on :9100.
         --drift / $DRIFT changes the traffic mix to simulate drift:
           none      holdout reviews as they are
           negative  only negative reviews (prediction drift)
           short     only review titles (input drift: much shorter texts)
"""

import argparse
import os
import random
import time
from collections import defaultdict

import requests
from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    push_to_gateway,
    start_http_server,
)

from sentiment import config
from sentiment.data.io import get_dataset, read_frame

SERVE_URL = os.environ.get(
    "SERVING_BASE_URL", "http://clearml-serving-inference.clearml-serving:8080/serve"
).rstrip("/")
PUSHGATEWAY = os.environ.get(
    "PUSHGATEWAY", "clearml-serving-prometheus-pushgateway.clearml-serving:9091"
)


def load_holdout(version: str) -> list[dict]:
    frame = read_frame(get_dataset(config.HOLDOUT_DATASET, version))
    return frame[["title", "text", "label"]].to_dict("records")


def f1_score(y_true: list[int], y_pred: list[int]) -> float:
    tp = sum(t == p == 1 for t, p in zip(y_true, y_pred, strict=True))
    fp = sum(t == 0 and p == 1 for t, p in zip(y_true, y_pred, strict=True))
    fn = sum(t == 1 and p == 0 for t, p in zip(y_true, y_pred, strict=True))
    return 2 * tp / (2 * tp + fp + fn) if tp else 0.0


def quality(endpoint: str, n: int, batch: int, holdout_version: str) -> None:
    sample = random.sample(load_holdout(holdout_version), n)
    url = f"{SERVE_URL}/{endpoint}"
    by_model = defaultdict(lambda: ([], []))  # (engine, model) -> (y_true, y_pred)
    errors = 0
    for i in range(0, n, batch):
        chunk = sample[i : i + batch]
        body = {"reviews": [{"title": r["title"], "text": r["text"]} for r in chunk]}
        try:
            response = requests.post(url, json=body, timeout=60)
            response.raise_for_status()
        except requests.RequestException as exc:
            errors += len(chunk)
            print(f"batch {i // batch}: {exc}")
            continue
        result = response.json()
        key = (result.get("engine", "unknown"), (result.get("model_id") or "unknown")[:8])
        y_true, y_pred = by_model[key]
        y_true += [r["label"] for r in chunk]
        y_pred += [p["label"] for p in result["predictions"]]

    registry = CollectorRegistry()

    def gauge(name: str, doc: str, labels: list[str]) -> Gauge:
        return Gauge(name, doc, labels, registry=registry)

    per_model = ["endpoint", "engine", "model"]
    accuracy = gauge("sentiment_probe_accuracy", "Accuracy on a holdout sample", per_model)
    f1 = gauge("sentiment_probe_f1", "F1 on a holdout sample", per_model)
    reviews = gauge("sentiment_probe_reviews", "Reviews scored", per_model)
    failed = gauge("sentiment_probe_errors", "Reviews whose request failed", ["endpoint"])
    last_run = gauge("sentiment_probe_last_run_timestamp_seconds", "Last run", ["endpoint"])
    last_ok = gauge(
        "sentiment_probe_last_success_timestamp_seconds", "Last run without errors", ["endpoint"]
    )

    for (engine, model), (y_true, y_pred) in by_model.items():
        acc = sum(t == p for t, p in zip(y_true, y_pred, strict=True)) / len(y_true)
        accuracy.labels(endpoint, engine, model).set(acc)
        f1.labels(endpoint, engine, model).set(f1_score(y_true, y_pred))
        reviews.labels(endpoint, engine, model).set(len(y_true))
        print(f"{endpoint} {engine} {model}: {len(y_true)} reviews, accuracy {acc:.4f}")
    failed.labels(endpoint).set(errors)
    now = time.time()
    last_run.labels(endpoint).set(now)
    if errors == 0:
        last_ok.labels(endpoint).set(now)
    # PUT replaces the whole group, so models that left the route disappear.
    push_to_gateway(
        PUSHGATEWAY,
        job="sentiment_quality_probe",
        registry=registry,
        grouping_key={"endpoint": endpoint},
    )


def load(endpoint: str, rps: float, drift: str, holdout_version: str) -> None:
    holdout = load_holdout(holdout_version)
    if drift == "negative":
        holdout = [r for r in holdout if r["label"] == 0]
    elif drift == "short":
        holdout = [{"title": "", "text": r["title"], "label": r["label"]} for r in holdout]
    url = f"{SERVE_URL}/{endpoint}"

    requests_total = Counter(
        "sentiment_client_requests", "Requests sent by the load generator",
        ["endpoint", "engine", "model", "status"],
    )  # fmt: skip
    latency = Histogram(
        "sentiment_client_latency_seconds", "Client-side request latency",
        ["endpoint", "engine"],
        buckets=(0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
    )  # fmt: skip
    Gauge("sentiment_client_drift_mode", "Active drift simulation", ["mode"]).labels(drift).set(1)
    start_http_server(9100)
    print(f"load: {rps} req/s to {url}, drift={drift}, {len(holdout)} reviews")

    interval = 1.0 / rps
    while True:
        started = time.perf_counter()
        review = random.choice(holdout)
        engine, model, status = "none", "none", "error"
        try:
            response = requests.post(
                url, json={"title": review["title"], "text": review["text"]}, timeout=30
            )
            status = str(response.status_code)
            if response.ok:
                body = response.json()
                engine = body.get("engine", "unknown")
                model = (body.get("model_id") or "unknown")[:8]
        except requests.RequestException:
            pass
        elapsed = time.perf_counter() - started
        requests_total.labels(endpoint, engine, model, status).inc()
        latency.labels(endpoint, engine).observe(elapsed)
        time.sleep(max(0.0, interval - elapsed))


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("mode", choices=["quality", "load"])
    parser.add_argument("--endpoint", default=os.environ.get("ENDPOINT", "sentiment_live"))
    parser.add_argument("--holdout-version", default="1.0")
    parser.add_argument("-n", type=int, default=int(os.environ.get("PROBE_REVIEWS", 320)))
    parser.add_argument("--batch", type=int, default=1, help="reviews per request")
    parser.add_argument("--rps", type=float, default=float(os.environ.get("RPS", 2)))
    parser.add_argument(
        "--drift", choices=["none", "negative", "short"], default=os.environ.get("DRIFT", "none")
    )
    args = parser.parse_args()
    if args.mode == "quality":
        # Comma-separated: probe the routed production URL and each real endpoint.
        for endpoint in args.endpoint.split(","):
            quality(endpoint.strip(), args.n, args.batch, args.holdout_version)
    else:
        load(args.endpoint, args.rps, args.drift, args.holdout_version)


if __name__ == "__main__":
    main()
