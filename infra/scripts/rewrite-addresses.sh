#!/usr/bin/env bash
# After moving ClearML data to a host with a different address: rewrite the
# addresses ClearML stored with the data to this host's public URLs
# (lib/platform.sh). Covered, as found in a scan of real data:
#   MongoDB  model.uri, task artifact URIs, task output destination, report
#            text, any other string field (walked recursively)
#   Elastic  event strings: plot tables with links into the web UI, log lines
# Old addresses are the NodePort URLs of OLD_NODE_IP (default: home VM).
#
# Usage: rewrite-addresses.sh [--dry-run]
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/config}"
# shellcheck source=lib/platform.sh
. "$REPO_ROOT/infra/scripts/lib/platform.sh"

OLD_NODE_IP="${OLD_NODE_IP:-192.168.1.15}"
DRY_RUN=false
[[ "${1:-}" == --dry-run ]] && DRY_RUN=true

# Longest prefixes first, so /serve is matched before the bare port.
mapping="$(python3 - "$OLD_NODE_IP" "$SERVE_URL" "$FILES_URL" "$API_URL" "$WEB_URL" "$GRAFANA_URL" <<'EOF'
import json, sys
old, serve, files, api, web, grafana = sys.argv[1:]
pairs = [
    (f"http://{old}:30090/serve", serve),
    (f"http://{old}:30081", files),
    (f"http://{old}:30008", api),
    (f"http://{old}:30080", web),
    (f"http://{old}:30030", grafana),
]
print(json.dumps([[a, b] for a, b in pairs if a != b]))
EOF
)"
echo "mapping: $mapping"
[[ "$mapping" != "[]" ]] || { echo "nothing to rewrite"; exit 0; }

echo "== MongoDB"
{
  echo "const MAPPING = $mapping; const DRY_RUN = $DRY_RUN;"
  cat "$REPO_ROOT/infra/scripts/rewrite_addresses.js"
} | kubectl -n clearml exec -i deploy/clearml-mongodb -- mongosh --quiet --file /dev/stdin

echo "== Elasticsearch"
kubectl -n clearml port-forward svc/clearml-elastic-master 9201:9200 >/dev/null 2>&1 &
forward=$!
trap 'kill $forward 2>/dev/null || true' EXIT
sleep 3
python3 "$REPO_ROOT/infra/scripts/rewrite_addresses_es.py" "http://127.0.0.1:9201" "$mapping" "$DRY_RUN"
