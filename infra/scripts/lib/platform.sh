# Public addresses of the platform, shared by the deploy scripts (source it).
#
# Per-host settings live in $PLATFORM_ENV (default ~/.mlops-platform.env,
# not in git); every value has a default that matches the home VM:
#   ACCESS_MODE  nodeport  http://<NODE_IP>:<NodePort> (home LAN, the default)
#                ingress   https://<service>.<DOMAIN> through Traefik with
#                          Let's Encrypt certificates (public cloud VM)
#   NODE_IP      address clients use to reach the node: the LAN address at
#                home, the public address in the cloud
#   DOMAIN       ingress mode only; default <NODE_IP with dashes>.sslip.io,
#                a wildcard DNS name that resolves to NODE_IP
#   INGRESS_TLS  ingress mode only; "false" serves plain HTTP (for testing the
#                routes on a LAN, where Let's Encrypt cannot reach the node)
#
# Defines WEB_URL API_URL FILES_URL SERVE_URL UI_URL GRAFANA_URL
# PROMETHEUS_URL ALERTMANAGER_URL, plus HOSTNAMES (ingress mode) and
# LOCAL_API_URL (the apiserver NodePort on the node itself, for host scripts
# that must work before any public route exists).

PLATFORM_ENV="${PLATFORM_ENV:-$HOME/.mlops-platform.env}"
if [[ -f "$PLATFORM_ENV" ]]; then
  # shellcheck disable=SC1090
  . "$PLATFORM_ENV"
fi

ACCESS_MODE="${ACCESS_MODE:-nodeport}"
NODE_IP="${NODE_IP:-192.168.1.15}"
LOCAL_API_URL="http://127.0.0.1:30008"

case "$ACCESS_MODE" in
  nodeport)
    WEB_URL="http://$NODE_IP:30080"
    API_URL="http://$NODE_IP:30008"
    FILES_URL="http://$NODE_IP:30081"
    SERVE_URL="http://$NODE_IP:30090/serve"
    UI_URL="http://$NODE_IP:30501"
    GRAFANA_URL="http://$NODE_IP:30030"
    PROMETHEUS_URL="http://$NODE_IP:30909"
    ALERTMANAGER_URL=""  # not exposed in this mode
    HOSTNAMES=()
    ;;
  ingress)
    DOMAIN="${DOMAIN:-${NODE_IP//./-}.sslip.io}"
    INGRESS_TLS="${INGRESS_TLS:-true}"
    scheme=https
    [[ "$INGRESS_TLS" == true ]] || scheme=http
    WEB_URL="$scheme://app.$DOMAIN"  # ClearML's naming: app/api/files
    API_URL="$scheme://api.$DOMAIN"
    FILES_URL="$scheme://files.$DOMAIN"
    SERVE_URL="$scheme://serve.$DOMAIN/serve"
    UI_URL="$scheme://ui.$DOMAIN"
    GRAFANA_URL="$scheme://grafana.$DOMAIN"
    PROMETHEUS_URL="$scheme://prometheus.$DOMAIN"
    ALERTMANAGER_URL="$scheme://alertmanager.$DOMAIN"
    HOSTNAMES=(app api files serve ui grafana prometheus alertmanager)
    unset scheme
    ;;
  *)
    echo "unknown ACCESS_MODE=$ACCESS_MODE (expected nodeport or ingress)" >&2
    return 1 2>/dev/null || exit 1
    ;;
esac
