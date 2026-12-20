#!/usr/bin/env bash
# Deploy the monitoring workloads (quality probe CronJob, load generator,
# metrics Services) and turn on request statistics for the endpoints.
# Run after deploy-clearml-serving.sh.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SECRETS_DIR="${SECRETS_DIR:-$HOME/.mlops-secrets}"
NAMESPACE="${NAMESPACE:-clearml-serving}"
IMAGE="localhost/sentiment-monitor:0.1.0"
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/config}"
# shellcheck source=lib/platform.sh
. "$REPO_ROOT/infra/scripts/lib/platform.sh"

set -a
# shellcheck disable=SC1091
. "$SECRETS_DIR/agent.env"
set +a

# The probes read the holdout dataset from ClearML.
kubectl -n "$NAMESPACE" create secret generic clearml-api-creds \
  --from-literal=CLEARML_API_ACCESS_KEY="$CLEARML_AGENT_ACCESS_KEY" \
  --from-literal=CLEARML_API_SECRET_KEY="$CLEARML_AGENT_SECRET_KEY" \
  --from-literal=CLEARML_API_HOST="$API_URL" \
  --from-literal=CLEARML_FILES_HOST="$FILES_URL" \
  --from-literal=CLEARML_WEB_HOST="$WEB_URL" \
  --dry-run=client -o yaml | kubectl apply -f -

"$REPO_ROOT/infra/scripts/build-image.sh" "$REPO_ROOT" "$IMAGE" \
  "$REPO_ROOT/infra/images/sentiment-monitor/Dockerfile"
kubectl apply -f "$REPO_ROOT/infra/k8s/monitoring.yaml"
kubectl -n "$NAMESPACE" rollout restart deployment/sentiment-load
kubectl -n "$NAMESPACE" rollout status deployment/sentiment-load --timeout 5m

cd "$REPO_ROOT"
uv run python sentiment/monitoring/setup_metrics.py

# First quality measurement right away instead of waiting for the schedule.
kubectl -n "$NAMESPACE" delete job sentiment-quality-probe-manual --ignore-not-found
kubectl -n "$NAMESPACE" create job sentiment-quality-probe-manual \
  --from=cronjob/sentiment-quality-probe
