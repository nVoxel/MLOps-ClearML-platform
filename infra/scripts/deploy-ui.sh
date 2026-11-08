#!/usr/bin/env bash
# Build the Streamlit UI image and (re)deploy it to the clearml-serving namespace.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
IMAGE="localhost/sentiment-ui:0.1.0"
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/config}"

"$REPO_ROOT/infra/scripts/build-image.sh" "$REPO_ROOT/ui" "$IMAGE"
kubectl apply -f "$REPO_ROOT/infra/k8s/ui.yaml"
# Same tag, new build: restart so the pod picks up the re-imported image.
kubectl -n clearml-serving rollout restart deployment/sentiment-ui
kubectl -n clearml-serving rollout status deployment/sentiment-ui --timeout 5m
