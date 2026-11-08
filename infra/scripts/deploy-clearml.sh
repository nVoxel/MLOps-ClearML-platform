#!/usr/bin/env bash
# Install or upgrade the ClearML server Helm release on the current cluster.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SECRETS_DIR="${SECRETS_DIR:-$HOME/.mlops-secrets}"
NAMESPACE="${NAMESPACE:-clearml}"
CHART_VERSION="${CLEARML_CHART_VERSION:-7.15.0}"
# k3s' bundled kubectl defaults to the root-only /etc/rancher/k3s/k3s.yaml.
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/config}"

"$REPO_ROOT/infra/scripts/gen-clearml-secrets.sh"

helm repo add clearml https://clearml.github.io/clearml-helm-charts >/dev/null 2>&1 || true
helm repo update clearml >/dev/null

kubectl create namespace "$NAMESPACE" --dry-run=client -o yaml | kubectl apply -f -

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
  --wait --timeout 20m

kubectl -n "$NAMESPACE" get pods,svc
