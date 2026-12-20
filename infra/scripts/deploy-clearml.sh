#!/usr/bin/env bash
# Install or upgrade the ClearML server Helm release on the current cluster.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SECRETS_DIR="${SECRETS_DIR:-$HOME/.mlops-secrets}"
NAMESPACE="${NAMESPACE:-clearml}"
CHART_VERSION="${CLEARML_CHART_VERSION:-7.15.0}"
# k3s' bundled kubectl defaults to the root-only /etc/rancher/k3s/k3s.yaml.
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/config}"
# shellcheck source=lib/platform.sh
. "$REPO_ROOT/infra/scripts/lib/platform.sh"

"$REPO_ROOT/infra/scripts/gen-clearml-secrets.sh"

helm repo add clearml https://clearml.github.io/clearml-helm-charts >/dev/null 2>&1 || true
helm repo update clearml >/dev/null

kubectl create namespace "$NAMESPACE" --dry-run=client -o yaml | kubectl apply -f -

# secure.conf is derived, never edited by hand:
#   - services_agent: the agent credentials (agent.env)
#   - fileserver: the chart hands fileserverKey/Secret to the file server pod
#     only. Without this block the apiserver keeps accepting the image's
#     built-in (public) credentials for this system-role account.
#   - session_secret: replaces the image's built-in default as well
umask 077
value() { sed -n "s/^  $1: \"\(.*\)\"$/\1/p" "$SECRETS_DIR/clearml-values.secret.yaml"; }
# shellcheck disable=SC1091
. "$SECRETS_DIR/agent.env"
# shellcheck disable=SC1091
. "$SECRETS_DIR/apiserver-session.env"
fileserver_key="$(value fileserverKey)"
fileserver_secret="$(value fileserverSecret)"
[[ -n "$fileserver_key" && -n "$fileserver_secret" ]] || {
  echo "fileserverKey/fileserverSecret missing in clearml-values.secret.yaml" >&2
  exit 1
}
cat >"$SECRETS_DIR/secure.conf" <<EOF
http {
  session_secret {
    apiserver: "$APISERVER_SESSION_SECRET"
  }
}
credentials {
  services_agent {
    user_key: "$CLEARML_AGENT_ACCESS_KEY"
    user_secret: "$CLEARML_AGENT_SECRET_KEY"
  }
  fileserver {
    role: "system"
    user_key: "$fileserver_key"
    user_secret: "$fileserver_secret"
  }
}
EOF

kubectl -n "$NAMESPACE" create secret generic clearml-apiserver-config \
  --from-file=apiserver.conf="$SECRETS_DIR/apiserver.conf" \
  --from-file=secure.conf="$SECRETS_DIR/secure.conf" \
  --dry-run=client -o yaml | kubectl apply -f -

# The apiserver reads its config only at start: roll it whenever the
# config files change (e.g. after rotating the agent credentials).
config_hash="$(cat "$SECRETS_DIR/apiserver.conf" "$SECRETS_DIR/secure.conf" | sha256sum | cut -c1-16)"

helm upgrade --install clearml clearml/clearml \
  --namespace "$NAMESPACE" \
  --version "$CHART_VERSION" \
  -f "$REPO_ROOT/infra/helm/clearml/values.yaml" \
  -f "$SECRETS_DIR/clearml-values.secret.yaml" \
  --set-string apiserver.podAnnotations.config-hash="$config_hash" \
  --set-string clearml.clientConfigurationApiUrl="$API_URL" \
  --set-string clearml.clientConfigurationFilesUrl="$FILES_URL" \
  --set-string clearml.cookieDomain="${DOMAIN:-}" \
  --wait --timeout 20m

# SDK configuration for scripts run on this host (training, pipelines,
# clearml-serving CLI). Written once; delete it to regenerate.
if [[ ! -f "$HOME/clearml.conf" ]]; then
  cat >"$HOME/clearml.conf" <<EOF
api {
  api_server: $API_URL
  web_server: $WEB_URL
  files_server: $FILES_URL
  credentials {
    access_key: "$CLEARML_AGENT_ACCESS_KEY"
    secret_key: "$CLEARML_AGENT_SECRET_KEY"
  }
}
EOF
elif ! grep -q "api_server: $API_URL" "$HOME/clearml.conf"; then
  echo "warning: ~/clearml.conf does not point to $API_URL" >&2
fi

kubectl -n "$NAMESPACE" get pods,svc
