#!/usr/bin/env bash
# Install or upgrade ClearML Serving (inference, Triton, statistics, Kafka,
# Prometheus, Alertmanager, Pushgateway, Grafana) into "clearml-serving".
#
# Creates on first run, outside git:
#   - the ClearML serving control task ("Amazon Reviews serving"), whose id is
#     stored in $SECRETS_DIR/serving.env as CLEARML_SERVING_TASK_ID
#   - a random Grafana admin password in $SECRETS_DIR/grafana.env
# Optional: $SECRETS_DIR/telegram.env (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID)
# switches the Alertmanager receiver to Telegram.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SECRETS_DIR="${SECRETS_DIR:-$HOME/.mlops-secrets}"
NAMESPACE="${NAMESPACE:-clearml-serving}"
CHART_VERSION="${CLEARML_SERVING_CHART_VERSION:-1.6.2}"
SERVICE_NAME="${SERVING_SERVICE_NAME:-Amazon Reviews serving}"
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/config}"
# shellcheck source=lib/platform.sh
. "$REPO_ROOT/infra/scripts/lib/platform.sh"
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

# Grafana dashboards are provisioned from this ConfigMap.
kubectl -n "$NAMESPACE" create configmap sentiment-dashboards \
  --from-file="$REPO_ROOT/infra/monitoring/grafana/" \
  --dry-run=client -o yaml | kubectl apply -f -

extra_values=()
if [[ -f "$SECRETS_DIR/telegram.env" ]]; then
  # shellcheck disable=SC1091
  . "$SECRETS_DIR/telegram.env"
  kubectl -n "$NAMESPACE" create secret generic alertmanager-telegram \
    --from-literal=bot_token="$TELEGRAM_BOT_TOKEN" \
    --dry-run=client -o yaml | kubectl apply -f -
  telegram_values="$SECRETS_DIR/alertmanager-telegram.values.yaml"
  proxy_line="# no proxy"
  if [[ -n "${TELEGRAM_PROXY_URL:-}" ]]; then
    proxy_line="http_config: {proxy_url: \"$TELEGRAM_PROXY_URL\"}"
  fi
  sed -e "s|__CHAT_ID__|$TELEGRAM_CHAT_ID|" -e "s|# __PROXY__|$proxy_line|" \
    "$REPO_ROOT/infra/helm/clearml-serving/values-telegram.template.yaml" >"$telegram_values"
  extra_values+=(-f "$telegram_values")
fi

helm repo add clearml https://clearml.github.io/clearml-helm-charts >/dev/null 2>&1 || true
helm repo update clearml >/dev/null

# The chart puts the API keys straight into the pod env, so they are passed
# here from the secrets file instead of living in values.yaml.
helm upgrade --install clearml-serving clearml/clearml-serving \
  --namespace "$NAMESPACE" \
  --version "$CHART_VERSION" \
  -f "$REPO_ROOT/infra/helm/clearml-serving/values.yaml" \
  -f "$REPO_ROOT/infra/helm/clearml-serving/values-monitoring.yaml" \
  "${extra_values[@]}" \
  --set-string clearml.apiAccessKey="$CLEARML_AGENT_ACCESS_KEY" \
  --set-string clearml.apiSecretKey="$CLEARML_AGENT_SECRET_KEY" \
  --set-string clearml.servingTaskId="$CLEARML_SERVING_TASK_ID" \
  --set-string clearml.apiHost="$API_URL" \
  --set-string clearml.filesHost="$FILES_URL" \
  --set-string clearml.webHost="$WEB_URL" \
  --set-string clearml.defaultBaseServeUrl="$SERVE_URL" \
  --set-string 'grafana.grafana\.ini.server.root_url'="$GRAFANA_URL" \
  --set-string prometheus.server.baseURL="$PROMETHEUS_URL" \
  --wait --timeout 20m >/dev/null

kubectl apply -f "$REPO_ROOT/infra/k8s/serving-nodeport.yaml" >/dev/null
kubectl -n "$NAMESPACE" get pods,svc
