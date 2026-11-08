"""Deployment strategies on top of ClearML Serving endpoints.

The production URL is /serve/sentiment_live, a ClearML Serving canary
endpoint that routes each request to one of two real endpoints by weight:
  stable     "sentiment"         scikit-learn pipeline (custom engine)
  candidate  "sentiment_triton"  ONNX model on Triton

Commands (only the routing changes; both endpoints keep running):
  canary --weight 0.1   send 10% of traffic to the candidate
  ab                    50 / 50 split for an A/B comparison
  promote               blue-green switch: 100% to the candidate
  rollback              100% back to the stable endpoint
  auto                  auto-update endpoint "sentiment_auto" that serves the
                        two newest *published* versions of a model and a canary
                        "sentiment_auto_live" giving the newest one --weight
  traffic               send N requests to an endpoint and log the observed
                        split and latency per engine/model to ClearML
"""

import argparse
import os
import statistics
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd
import requests
from clearml import Task

from sentiment import config
from sentiment.serving.deploy_model import clearml_serving, endpoint_package, serving_id

LIVE = "sentiment_live"
STABLE = "sentiment"
CANDIDATE = "sentiment_triton"
SERVE_URL = os.environ.get("SERVING_BASE_URL", "http://192.168.1.15:30090/serve")
SAMPLE_REVIEWS = [
    "Absolutely love it, works perfectly and arrived early!",
    "Terrible quality, broke after two days. Do not buy.",
    "Not bad, actually pretty nice for the price.",
    "The book was boring and way too long.",
    "Great sound, but the battery could be better.",
]


def route(service_id: str, weights: tuple[float, float]) -> None:
    clearml_serving(
        service_id,
        "model", "canary",
        "--endpoint", LIVE,
        "--weights", str(weights[0]), str(weights[1]),
        "--input-endpoints", STABLE, CANDIDATE,
    )  # fmt: skip
    print(f"/{LIVE}: {weights[0]:.0%} -> {STABLE}, {weights[1]:.0%} -> {CANDIDATE}")


def auto_update(service_id: str, model_name: str, weight: float) -> None:
    """Rolling updates: every newly published model joins at `weight`."""
    with tempfile.TemporaryDirectory() as tmp:
        clearml_serving(
            service_id,
            "model", "auto-update",
            "--engine", "custom",
            "--endpoint", "sentiment_auto",
            "--published",
            "--project", config.PROJECT,
            "--name", model_name,
            "--max-versions", "2",
            "--preprocess", str(endpoint_package("custom", Path(tmp))),
        )  # fmt: skip
    # Versions sorted newest first: the newest gets `weight`, the previous the rest.
    clearml_serving(
        service_id,
        "model", "canary",
        "--endpoint", "sentiment_auto_live",
        "--weights", str(weight), str(round(1 - weight, 3)),
        "--input-endpoint-prefix", "sentiment_auto",
    )  # fmt: skip


def traffic(endpoint: str, n: int) -> None:
    task = Task.init(
        project_name=config.PROJECT,
        task_name=f"проверка маршрутизации /{endpoint}",
        task_type=Task.TaskTypes.qc,
        reuse_last_task_id=False,
    )
    url = f"{SERVE_URL}/{endpoint}"
    counts, latency = Counter(), defaultdict(list)
    errors = Counter()
    for i in range(n):
        started = time.perf_counter()
        try:
            response = requests.post(
                url, json={"text": SAMPLE_REVIEWS[i % len(SAMPLE_REVIEWS)]}, timeout=30
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            status = getattr(exc.response, "status_code", None) or type(exc).__name__
            errors[status] += 1
            print(f"request {i}: {status} {getattr(exc.response, 'text', '')[:200]}")
            continue
        body = response.json()
        key = (body.get("engine", "?"), (body.get("model_id") or "?")[:8])
        counts[key] += 1
        latency[key].append((time.perf_counter() - started) * 1000)

    rows = [
        {
            "движок": engine,
            "модель": model,
            "запросов": c,
            "доля": round(c / n, 3),
            "p50, мс": round(statistics.median(latency[(engine, model)]), 1),
            "p95, мс": round(sorted(latency[(engine, model)])[int(0.95 * (c - 1))], 1),
        }
        for (engine, model), c in sorted(counts.items())
    ]
    rows += [
        {"движок": "ошибка", "модель": str(status), "запросов": c, "доля": round(c / n, 3)}
        for status, c in errors.items()
    ]
    table = pd.DataFrame(rows)
    logger = task.get_logger()
    logger.report_table(f"Распределение трафика /{endpoint}", f"{n} запросов", table_plot=table)
    logger.report_histogram(
        f"Доля запросов /{endpoint}",
        "доля",
        values=table["доля"].to_numpy(),
        xlabels=[f"{r['движок']} {r['модель']}" for r in rows],
        yaxis="доля",
    )
    print(table.to_string(index=False))


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--serving-id", default="")
    sub = parser.add_subparsers(dest="command", required=True)
    canary = sub.add_parser("canary")
    canary.add_argument("--weight", type=float, default=0.1)
    sub.add_parser("ab")
    sub.add_parser("promote")
    sub.add_parser("rollback")
    auto = sub.add_parser("auto")
    auto.add_argument("--model-name", default="tfidf-logreg")
    auto.add_argument("--weight", type=float, default=0.1)
    probe = sub.add_parser("traffic")
    probe.add_argument("--endpoint", default=LIVE)
    probe.add_argument("-n", type=int, default=200)
    args = parser.parse_args()

    if args.command == "traffic":
        traffic(args.endpoint, args.n)
        return

    service_id = serving_id(args.serving_id)
    if args.command == "canary":
        route(service_id, (round(1 - args.weight, 3), args.weight))
    elif args.command == "ab":
        route(service_id, (0.5, 0.5))
    elif args.command == "promote":
        route(service_id, (0.0, 1.0))
    elif args.command == "rollback":
        route(service_id, (1.0, 0.0))
    elif args.command == "auto":
        auto_update(service_id, args.model_name, args.weight)
    print("ClearML Serving picks up routing changes within ~30 s.")


if __name__ == "__main__":
    main()
