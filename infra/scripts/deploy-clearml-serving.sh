#!/usr/bin/env bash
# Install or upgrade ClearML Serving (inference, statistics, Kafka,
# Prometheus, Grafana) into the "clearml-serving" namespace.
#
# Creates on first run, outside git:
#   - the ClearML serving control task ("Amazon Reviews serving"), whose id is
#     stored in $SECRETS_DIR/serving.env as CLEARML_SERVING_TASK_ID
#   - a random Grafana admin password in $SECRETS_DIR/grafana.env
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SECRETS_DIR="${SECRETS_DIR:-$HOME/.mlops-secrets}"
NAMESPACE="${NAMESPACE:-clearml-serving}"
CHART_VERSION="${CLEARML_SERVING_CHART_VERSION:-1.6.2}"
SERVICE_NAME="${SERVING_SERVICE_NAME:-Amazon Reviews serving}"
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/config}"
umask 077

set -a
# shellcheck disable=SC1091
. "$SECRETS_DIR/agent.env"
set +a

cd "$REPO_ROOT"
if [[ ! -f "$SECRETS_DIR/serving.env" ]]; then
  out="$(uv run clearml-serving create --name "$SERVICE_NAME" 2>&1)"
  task_id="$(sed -n 's/.*New Serving Service created: id=\([0-9a-f]*\).*/\1/p' <<<"$out")"
  [[ -n "$task_id" ]] || { echo "$out" >&2; exit 1; }
  echo "CLEARML_SERVING_TASK_ID=$task_id" >"$SECRETS_DIR/serving.env"
fi
# shellcheck disable=SC1091
. "$SECRETS_DIR/serving.env"

if [[ ! -f "$SECRETS_DIR/grafana.env" ]]; then
  printf 'GRAFANA_ADMIN_USER=admin\nGRAFANA_ADMIN_PASSWORD=%s\n' \
    "$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 20 || true)" >"$SECRETS_DIR/grafana.env"
fi
# shellcheck disable=SC1091
. "$SECRETS_DIR/grafana.env"

kubectl create namespace "$NAMESPACE" --dry-run=client -o yaml | kubectl apply -f -
kubectl -n "$NAMESPACE" create secret generic grafana-admin \
  --from-literal=admin-user="$GRAFANA_ADMIN_USER" \
  --from-literal=admin-password="$GRAFANA_ADMIN_PASSWORD" \
  --dry-run=client -o yaml | kubectl apply -f -

helm repo add clearml https://clearml.github.io/clearml-helm-charts >/dev/null 2>&1 || true
helm repo update clearml >/dev/null

# The chart puts the API keys straight into the pod env, so they are passed
# here from the secrets file instead of living in values.yaml.
helm upgrade --install clearml-serving clearml/clearml-serving \
  --namespace "$NAMESPACE" \
  --version "$CHART_VERSION" \
  -f "$REPO_ROOT/infra/helm/clearml-serving/values.yaml" \
  ${SERVING_EXTRA_VALUES:+-f "$SERVING_EXTRA_VALUES"} \
  --set-string clearml.apiAccessKey="$CLEARML_AGENT_ACCESS_KEY" \
  --set-string clearml.apiSecretKey="$CLEARML_AGENT_SECRET_KEY" \
  --set-string clearml.servingTaskId="$CLEARML_SERVING_TASK_ID" \
  --wait --timeout 20m >/dev/null

kubectl apply -f "$REPO_ROOT/infra/k8s/serving-nodeport.yaml" >/dev/null
kubectl -n "$NAMESPACE" get pods,svc
