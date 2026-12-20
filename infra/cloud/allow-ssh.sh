#!/usr/bin/env bash
# Point the VM's SSH rule at this machine's current public address (for a
# home connection whose IP changes). Uses the Yandex Cloud API through yc, so
# it works even when SSH is already blocked. HTTP/HTTPS rules are untouched.
#
#   allow-ssh.sh [CIDR]   default: this machine's public IPv4 address/32
set -euo pipefail

SG_NAME="${VM_NAME:-mlops}-sg"
cidr="${1:-$(dig +short myip.opendns.com @resolver1.opendns.com -4)/32}"
[[ "$cidr" =~ ^[0-9.]+/[0-9]+$ ]] || { echo "bad CIDR: $cidr" >&2; exit 1; }

rules="$(yc vpc security-group get "$SG_NAME" --format json 2>/dev/null)"
old_ids="$(python3 -c '
import json, sys
for rule in json.load(sys.stdin)["rules"]:
    if rule.get("description") == "ssh-admin":
        print(rule["id"])
' <<<"$rules")"

args=(--add-rule "description=ssh-admin,direction=ingress,port=22,protocol=tcp,v4-cidrs=[$cidr]")
for id in $old_ids; do args+=(--delete-rule-id "$id"); done
yc vpc security-group update-rules "$SG_NAME" "${args[@]}" >/dev/null 2>&1
echo "SSH to the VM is now allowed from $cidr only"
