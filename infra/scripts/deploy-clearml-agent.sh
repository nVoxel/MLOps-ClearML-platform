#!/usr/bin/env bash
# Install or upgrade the ClearML Agent (Kubernetes glue) Helm release.
#
# Reads credentials from $SECRETS_DIR (never committed):
#   agent.env   CLEARML_AGENT_ACCESS_KEY / CLEARML_AGENT_SECRET_KEY
#               (written by gen-clearml-secrets.sh)
#   github.env  GIT_USER / GIT_PASS, a read-only GitHub token (optional;
#               without it the agent cannot clone a private repository)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SECRETS_DIR="${SECRETS_DIR:-$HOME/.mlops-secrets}"
NAMESPACE="${NAMESPACE:-clearml}"
CHART_VERSION="${CLEARML_AGENT_CHART_VERSION:-5.3.3}"
QUEUES=(default services)
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/config}"
# shellcheck source=lib/platform.sh
. "$REPO_ROOT/infra/scripts/lib/platform.sh"

set -a
# shellcheck disable=SC1091
. "$SECRETS_DIR/agent.env"
if [[ -f "$SECRETS_DIR/github.env" ]]; then
  # shellcheck disable=SC1091
  . "$SECRETS_DIR/github.env"
else
  echo "warning: $SECRETS_DIR/github.env not found, agent will not clone private repos" >&2
fi
set +a

secret_args=(
  --from-literal=agentk8sglue_key="$CLEARML_AGENT_ACCESS_KEY"
  --from-literal=agentk8sglue_secret="$CLEARML_AGENT_SECRET_KEY"
)
if [[ -n "${GIT_PASS:-}" ]]; then
  secret_args+=(--from-literal=git_user="${GIT_USER:-git}" --from-literal=git_pass="$GIT_PASS")
fi

kubectl -n "$NAMESPACE" create secret generic clearml-agent-creds "${secret_args[@]}" \
  --dry-run=client -o yaml | kubectl apply -f -

# Create the queues if missing (the glue image's launcher cannot do it).
api="$LOCAL_API_URL"
token="$(curl -fsS -u "$CLEARML_AGENT_ACCESS_KEY:$CLEARML_AGENT_SECRET_KEY" "$api/auth.login" \
  | jq -r .data.token)"
call() { curl -fsS -H "Authorization: Bearer $token" -H "Content-Type: application/json" -d "$2" "$api/$1"; }
for queue in "${QUEUES[@]}"; do
  if [[ "$(call queues.get_all "{\"name\": \"^$queue\$\"}" | jq '.data.queues | length')" == 0 ]]; then
    call queues.create "{\"name\": \"$queue\"}" >/dev/null
    echo "created queue $queue"
  fi
done

helm repo add clearml https://clearml.github.io/clearml-helm-charts >/dev/null 2>&1 || true
helm repo update clearml >/dev/null

# One glue release per queue (see values.yaml).
for queue in "${QUEUES[@]}"; do
  release="clearml-agent-$queue"
  helm upgrade --install "$release" clearml/clearml-agent \
    --namespace "$NAMESPACE" \
    --version "$CHART_VERSION" \
    -f "$REPO_ROOT/infra/helm/clearml-agent/values.yaml" \
    -f "$REPO_ROOT/infra/helm/clearml-agent/values-$queue.yaml" \
    --set-string agentk8sglue.apiServerUrlReference="$API_URL" \
    --set-string agentk8sglue.fileServerUrlReference="$FILES_URL" \
    --set-string agentk8sglue.webServerUrlReference="$WEB_URL" \
    --wait --timeout 10m >/dev/null
  # The glue pod reads credentials at start; restart it to pick up rotated ones.
  kubectl -n "$NAMESPACE" rollout restart "deployment/$release" >/dev/null
  kubectl -n "$NAMESPACE" rollout status "deployment/$release" --timeout 5m
done
