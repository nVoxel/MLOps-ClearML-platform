#!/usr/bin/env bash
# Route traffic to Telegram (and only Telegram) through an AmneziaWG tunnel,
# so Alertmanager can reach api.telegram.org from a network that blocks it.
#
# Input: an AmneziaWG client config at $SECRETS_DIR/amneziawg.conf (never
# committed). The script installs AmneziaWG (ppa:amnezia/ppa, DKMS module),
# writes /etc/amnezia/amneziawg/awg0.conf from that config with:
#   - AllowedIPs replaced by Telegram's published IPv4 ranges, so all other
#     traffic (LAN, image pulls, GitHub, ClearML) keeps using the normal route
#   - DNS lines dropped, so the host keeps its own resolver
#   - TCP MSS clamping, so pod traffic (flannel MTU 1450) fits the tunnel
# and enables awg-quick@awg0. Pods reach Telegram through the node's routing
# table (flannel masquerades pod traffic), no proxy settings needed.
set -euo pipefail

SECRETS_DIR="${SECRETS_DIR:-$HOME/.mlops-secrets}"
SOURCE_CONF="$SECRETS_DIR/amneziawg.conf"
TARGET_CONF=/etc/amnezia/amneziawg/awg0.conf
# https://core.telegram.org/resources/cidr.txt (IPv4 part)
TELEGRAM_CIDRS="91.108.56.0/22, 91.108.4.0/22, 91.108.8.0/22, 91.108.16.0/22, 91.108.12.0/22, 149.154.160.0/20, 91.105.192.0/23, 91.108.20.0/22, 185.76.151.0/24"

[[ -f "$SOURCE_CONF" ]] || { echo "missing $SOURCE_CONF" >&2; exit 1; }

if ! command -v awg-quick >/dev/null; then
  sudo add-apt-repository -y ppa:amnezia/ppa >/dev/null
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq amneziawg >/dev/null
fi

tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
chmod 600 "$tmp"
awk -v cidrs="$TELEGRAM_CIDRS" '
  /^[[:space:]]*\[Interface\]/ { print; section = "interface"; next }
  /^[[:space:]]*\[Peer\]/ {
    print
    print "AllowedIPs = " cidrs
    section = "peer"
    next
  }
  section == "interface" && /^[[:space:]]*DNS[[:space:]]*=/ { next }
  section == "interface" && /^[[:space:]]*(PostUp|PostDown|Table)[[:space:]]*=/ { next }
  section == "peer" && /^[[:space:]]*AllowedIPs[[:space:]]*=/ { next }
  { print }
' "$SOURCE_CONF" >"$tmp"
# Clamp TCP MSS for forwarded (pod) traffic leaving through the tunnel.
sed -i '/^\[Interface\]/a PostUp = iptables -t mangle -A FORWARD -o %i -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu\nPostDown = iptables -t mangle -D FORWARD -o %i -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu' "$tmp"

grep -q '^\[Peer\]' "$tmp" || { echo "no [Peer] section in $SOURCE_CONF" >&2; exit 1; }

sudo install -d -m 700 /etc/amnezia/amneziawg
sudo install -m 600 "$tmp" "$TARGET_CONF"
sudo systemctl enable awg-quick@awg0 >/dev/null 2>&1
sudo systemctl restart awg-quick@awg0

ip route show dev awg0
curl -sS -o /dev/null -m 20 -w "api.telegram.org: HTTP %{http_code} in %{time_total}s\n" \
  https://api.telegram.org/
