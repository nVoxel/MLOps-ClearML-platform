"""Turn on ClearML Serving request statistics for the sentiment endpoints.

For every request to a configured endpoint the inference service sends the
latency, a request counter and the custom values reported by the endpoint
code (p_positive, positive_share, review_words) through Kafka to the
statistics service, which exposes them to Prometheus as
"<endpoint>:<variable>" histograms (for example "sentiment:_latency_bucket").
"""

import argparse

from sentiment.serving.deploy_model import clearml_serving, serving_id

ENDPOINTS = ["sentiment", "sentiment_triton", "sentiment_auto/*"]
VARIABLES = [
    "p_positive=0,0.1,0.2,0.3,0.4,0.5,0.6,0.7,0.8,0.9,1.0",
    "positive_share=0,0.25,0.5,0.75,1.0",
    "review_words=0,10,25,50,75,100,150,200,300,500,1000",
]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serving-id", default="")
    parser.add_argument("--log-freq", type=float, default=1.0, help="share of requests to log")
    args = parser.parse_args()

    service_id = serving_id(args.serving_id)
    for endpoint in ENDPOINTS:
        clearml_serving(
            service_id,
            "metrics", "add",
            "--endpoint", endpoint,
            "--log-freq", str(args.log_freq),
            "--variable-scalar", *VARIABLES,
        )  # fmt: skip
    clearml_serving(service_id, "metrics", "list")


if __name__ == "__main__":
    main()
