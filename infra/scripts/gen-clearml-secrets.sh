#!/usr/bin/env bash
# Generate ClearML server secrets on the cluster host (idempotent).
#
# Writes into $SECRETS_DIR (default ~/.mlops-secrets, mode 700):
#   clearml-values.secret.yaml  extra Helm values with random server keys
#   apiserver.conf              fixed web users (login/password)
#   apiserver-session.env       apiserver session signing secret
#   agent.env                   services-agent API credentials
#   web-login.txt               web UI login for the human user
# deploy-clearml.sh renders the apiserver's secure.conf from these files.
# Nothing in this directory may be committed.
set -euo pipefail

SECRETS_DIR="${SECRETS_DIR:-$HOME/.mlops-secrets}"
WEB_USER="${WEB_USER:-voxel}"

mkdir -p "$SECRETS_DIR"
chmod 700 "$SECRETS_DIR"
umask 077

rand() { # rand <length> <charset>
  # tr gets SIGPIPE once head has enough bytes; that is expected.
  LC_ALL=C tr -dc "$2" </dev/urandom 2>/dev/null | head -c "$1" || true
}
key() { rand 20 'A-Z0-9'; }
secret() { rand 50 'A-Za-z0-9'; }

# Added after the first release; created on its own for existing installs.
if [[ ! -f "$SECRETS_DIR/apiserver-session.env" ]]; then
  echo "APISERVER_SESSION_SECRET=$(secret)" >"$SECRETS_DIR/apiserver-session.env"
fi

if [[ -f "$SECRETS_DIR/clearml-values.secret.yaml" ]]; then
  echo "Secrets already exist in $SECRETS_DIR, not regenerating."
  exit 0
fi

agent_key="$(key)"
agent_secret="$(secret)"
web_password="$(rand 20 'A-Za-z0-9')"

cat >"$SECRETS_DIR/clearml-values.secret.yaml" <<EOF
clearml:
  defaultCompany: "$(rand 32 'a-f0-9')"
  apiserverKey: "$(key)"
  apiserverSecret: "$(secret)"
  fileserverKey: "$(key)"
  fileserverSecret: "$(secret)"
  readinessprobeKey: "$(key)"
  readinessprobeSecret: "$(secret)"
  secureAuthTokenSecret: "$(secret)"
  testUserKey: "$(key)"
  testUserSecret: "$(secret)"
EOF

cat >"$SECRETS_DIR/apiserver.conf" <<EOF
auth {
  fixed_users {
    enabled: true
    pass_hashed: false
    users: [
      {
        username: "$WEB_USER"
        password: "$web_password"
        name: "$WEB_USER"
      }
    ]
  }
}
EOF

cat >"$SECRETS_DIR/agent.env" <<EOF
CLEARML_AGENT_ACCESS_KEY=$agent_key
CLEARML_AGENT_SECRET_KEY=$agent_secret
EOF

printf 'user: %s\npassword: %s\n' "$WEB_USER" "$web_password" >"$SECRETS_DIR/web-login.txt"

echo "Secrets written to $SECRETS_DIR"
