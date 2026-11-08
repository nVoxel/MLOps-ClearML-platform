#!/usr/bin/env bash
# Replace the services-agent API credentials with new random ones and roll
# them out to the ClearML apiserver and the agent.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SECRETS_DIR="${SECRETS_DIR:-$HOME/.mlops-secrets}"
umask 077

API="${CLEARML_API_HOST:-http://192.168.1.15:30008}"
old_key="$(sed -n 's/^CLEARML_AGENT_ACCESS_KEY=//p' "$SECRETS_DIR/agent.env")"

rand() { LC_ALL=C tr -dc "$2" </dev/urandom 2>/dev/null | head -c "$1" || true; }
key="$(rand 20 'A-Z0-9')"
secret="$(rand 50 'A-Za-z0-9')"

cat >"$SECRETS_DIR/secure.conf" <<EOF
credentials {
  services_agent {
    user_key: "$key"
    user_secret: "$secret"
  }
}
EOF
printf 'CLEARML_AGENT_ACCESS_KEY=%s\nCLEARML_AGENT_SECRET_KEY=%s\n' "$key" "$secret" \
  >"$SECRETS_DIR/agent.env"

"$REPO_ROOT/infra/scripts/deploy-clearml.sh" >/dev/null
"$REPO_ROOT/infra/scripts/deploy-clearml-agent.sh" >/dev/null

# Make sure the old key no longer works (revoke it if it still exists).
token="$(curl -fsS -u "$key:$secret" "$API/auth.login" | jq -r .data.token)"
curl -sS -o /dev/null -H "Authorization: Bearer $token" -H "Content-Type: application/json" \
  -d "{\"access_key\": \"$old_key\"}" "$API/auth.revoke_credentials" || true
if [[ "$(curl -s -o /dev/null -w '%{http_code}' -u "$old_key:x" "$API/auth.login")" == 200 ]]; then
  echo "error: old agent key still accepted" >&2
  exit 1
fi
echo "Agent credentials rotated."
