#!/usr/bin/env bash
# Publish the platform through Traefik (ACCESS_MODE=ingress, see
# lib/platform.sh): one HTTPS hostname per service under $DOMAIN.
#
#   deploy-ingress.sh           create or update the routes
#   deploy-ingress.sh --delete  remove them again (Traefik settings stay)
#
# With INGRESS_TLS=true (default) it also
#   - configures Traefik for Let's Encrypt and the HTTP -> HTTPS redirect
#   - points the public hostnames at Traefik's in-cluster address, for pods
#     (CoreDNS) and for this host (/etc/hosts): ClearML stores file links
#     with the public files URL, and the pods that upload and download them
#     should not depend on the cloud routing traffic back to its own address
# INGRESS_TLS=false serves plain HTTP and skips all of that; it exists to
# test the routes on a LAN.
#
# Prometheus and Alertmanager sit behind a login generated on first run:
# $SECRETS_DIR/monitoring-login.env (never committed).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SECRETS_DIR="${SECRETS_DIR:-$HOME/.mlops-secrets}"
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/config}"
# shellcheck source=lib/platform.sh
. "$REPO_ROOT/infra/scripts/lib/platform.sh"
umask 077

if [[ "$ACCESS_MODE" != ingress ]]; then
  echo "ACCESS_MODE=$ACCESS_MODE: set ACCESS_MODE=ingress in $PLATFORM_ENV first" >&2
  exit 1
fi

HOSTS_BEGIN="# BEGIN mlops-platform ingress"
HOSTS_END="# END mlops-platform ingress"

render() {
  local entrypoint=web tls_spec=null
  if [[ "$INGRESS_TLS" == true ]]; then
    entrypoint=websecure
    tls_spec='{certResolver: letsencrypt}'
  fi
  DOMAIN="$DOMAIN" ENTRYPOINT="$entrypoint" TLS_SPEC="$tls_spec" \
    envsubst '${DOMAIN} ${ENTRYPOINT} ${TLS_SPEC}' <"$REPO_ROOT/infra/k8s/ingress.yaml"
}

remove_hosts_block() {
  sudo sed -i "/^$HOSTS_BEGIN\$/,/^$HOSTS_END\$/d" /etc/hosts
}

if [[ "${1:-}" == --delete ]]; then
  render | kubectl delete --ignore-not-found -f -
  kubectl -n kube-system delete configmap coredns-custom --ignore-not-found
  remove_hosts_block
  exit 0
fi

# Routes can exist before their services: deploy this first, so agents and
# serving reach the public names from their first start.
for namespace in clearml clearml-serving; do
  kubectl create namespace "$namespace" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
done

# Login for Prometheus and Alertmanager.
if [[ ! -f "$SECRETS_DIR/monitoring-login.env" ]]; then
  password="$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom 2>/dev/null | head -c 20 || true)"
  printf 'MONITORING_USER=reviewer\nMONITORING_PASSWORD=%s\n' "$password" \
    >"$SECRETS_DIR/monitoring-login.env"
fi
# shellcheck disable=SC1091
. "$SECRETS_DIR/monitoring-login.env"
htpasswd_line="$MONITORING_USER:$(printf '%s' "$MONITORING_PASSWORD" | openssl passwd -apr1 -stdin)"
kubectl -n clearml-serving create secret generic monitoring-basic-auth \
  --from-literal=users="$htpasswd_line" \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null

if [[ "$INGRESS_TLS" == true ]]; then
  kubectl apply -f "$REPO_ROOT/infra/k8s/traefik-config.yaml"
  # k3s' helm-controller re-renders Traefik; wait for the new pod.
  sleep 20
  kubectl -n kube-system rollout status deployment/traefik --timeout 5m
fi

render | kubectl apply -f -

if [[ "$INGRESS_TLS" == true ]]; then
  domain_re="${DOMAIN//./\\.}"
  kubectl -n kube-system create configmap coredns-custom \
    --from-literal=mlops-platform.override="rewrite stop name regex (.+)\\.$domain_re traefik.kube-system.svc.cluster.local answer auto" \
    --dry-run=client -o yaml | kubectl apply -f -
  kubectl -n kube-system rollout restart deployment/coredns
  kubectl -n kube-system rollout status deployment/coredns --timeout 2m

  traefik_ip="$(kubectl -n kube-system get service traefik -o jsonpath='{.spec.clusterIP}')"
  remove_hosts_block
  {
    echo "$HOSTS_BEGIN"
    for name in "${HOSTNAMES[@]}"; do echo "$traefik_ip $name.$DOMAIN"; done
    echo "$HOSTS_END"
  } | sudo tee -a /etc/hosts >/dev/null
fi

cat <<EOF
ClearML       $WEB_URL
Streamlit     $UI_URL
Model API     $SERVE_URL/<endpoint>
Grafana       $GRAFANA_URL
Prometheus    $PROMETHEUS_URL     (login: $SECRETS_DIR/monitoring-login.env)
Alertmanager  $ALERTMANAGER_URL
EOF
