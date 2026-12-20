#!/usr/bin/env bash
# Create the cloud node in Yandex Cloud with the yc CLI (run on a laptop that
# has yc configured). Starts billing. Creates, if missing:
#   - security group: 80 and 443 open to everyone (Traefik), 22 only from
#     ADMIN_CIDR; nothing else reaches the VM (NodePorts, k8s API, kubelet,
#     flannel stay closed)
#   - a reserved static public IP: ClearML stores file links with the public
#     address, so it must survive a stop/start
#   - the VM: Ubuntu 24.04, user "voxel" with SSH key login only
# and finally writes ~/.mlops-platform.env on the VM (ACCESS_MODE=ingress,
# NODE_IP=<public IP>), which the deploy scripts read.
#
# Settings (environment): VM_NAME, ZONE, SUBNET, PLATFORM, CORES,
# CORE_FRACTION, MEMORY_GB, DISK_GB, SSH_KEY (public key file), ADMIN_CIDR
# (default: this machine's public IPv4 address, looked up via OpenDNS).
set -euo pipefail

VM_NAME="${VM_NAME:-mlops}"
ZONE="${ZONE:-ru-central1-d}"  # ru-central1-b refused new VMs (2026-12)
SUBNET="${SUBNET:-default-$ZONE}"
PLATFORM="${PLATFORM:-standard-v3}"  # Intel Ice Lake
CORES="${CORES:-4}"
CORE_FRACTION="${CORE_FRACTION:-100}"
MEMORY_GB="${MEMORY_GB:-16}"
DISK_GB="${DISK_GB:-64}"
SSH_KEY="${SSH_KEY:-$HOME/.ssh/mlops_vm.pub}"
SG_NAME="$VM_NAME-sg"
IP_NAME="$VM_NAME-ip"
VM_USER=voxel

yc_json() { yc "$@" --format json 2>/dev/null; }
field() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }

if [[ -z "${ADMIN_CIDR:-}" ]]; then
  ADMIN_CIDR="$(dig +short myip.opendns.com @resolver1.opendns.com -4)/32"
fi
[[ "$ADMIN_CIDR" =~ ^[0-9.]+/[0-9]+$ ]] || { echo "bad ADMIN_CIDR: $ADMIN_CIDR" >&2; exit 1; }
[[ -f "$SSH_KEY" ]] || { echo "missing SSH public key $SSH_KEY" >&2; exit 1; }

subnet_json="$(yc_json vpc subnet get "$SUBNET")"
subnet_id="$(field 'd["id"]' <<<"$subnet_json")"
network_id="$(field 'd["network_id"]' <<<"$subnet_json")"

if ! yc_json vpc security-group get "$SG_NAME" >/dev/null; then
  yc vpc security-group create --name "$SG_NAME" --network-id "$network_id" \
    --description "MLOps platform: HTTPS for everyone, SSH for the admin" \
    --rule "description=http-acme-redirect,direction=ingress,port=80,protocol=tcp,v4-cidrs=[0.0.0.0/0]" \
    --rule "description=https,direction=ingress,port=443,protocol=tcp,v4-cidrs=[0.0.0.0/0]" \
    --rule "description=ssh-admin,direction=ingress,port=22,protocol=tcp,v4-cidrs=[$ADMIN_CIDR]" \
    --rule "description=egress,direction=egress,from-port=0,to-port=65535,protocol=any,v4-cidrs=[0.0.0.0/0]" \
    >/dev/null
fi
sg_id="$(yc_json vpc security-group get "$SG_NAME" | field 'd["id"]')"

if ! yc_json vpc address get "$IP_NAME" >/dev/null; then
  yc vpc address create --name "$IP_NAME" --external-ipv4 "zone=$ZONE" >/dev/null
fi
public_ip="$(yc_json vpc address get "$IP_NAME" | field 'd["external_ipv4_address"]["address"]')"

if ! yc_json compute instance get "$VM_NAME" >/dev/null; then
  user_data="$(mktemp)"
  trap 'rm -f "$user_data"' EXIT
  cat >"$user_data" <<EOF
#cloud-config
ssh_pwauth: false
users:
  - name: $VM_USER
    groups: [sudo]
    shell: /bin/bash
    sudo: "ALL=(ALL) NOPASSWD:ALL"
    ssh_authorized_keys:
      - $(cat "$SSH_KEY")
EOF
  yc compute instance create \
    --name "$VM_NAME" \
    --zone "$ZONE" \
    --platform "$PLATFORM" \
    --cores "$CORES" --core-fraction "$CORE_FRACTION" --memory "${MEMORY_GB}GB" \
    --create-boot-disk "image-folder-id=standard-images,image-family=ubuntu-2404-lts,type=network-ssd,size=${DISK_GB}GB" \
    --network-interface "subnet-id=$subnet_id,nat-ip-version=ipv4,nat-address=$public_ip,security-group-ids=$sg_id" \
    --metadata-from-file "user-data=$user_data" \
    >/dev/null
fi

echo "waiting for SSH on $public_ip ..."
for _ in $(seq 1 60); do
  if ssh -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=accept-new \
    -i "${SSH_KEY%.pub}" "$VM_USER@$public_ip" true 2>/dev/null; then
    break
  fi
  sleep 5
done

ssh -i "${SSH_KEY%.pub}" "$VM_USER@$public_ip" \
  "umask 077; printf 'ACCESS_MODE=ingress\nNODE_IP=%s\n' '$public_ip' > ~/.mlops-platform.env"

cat <<EOF
VM $VM_NAME is up: $public_ip (SSH from $ADMIN_CIDR only)
Platform domain: ${public_ip//./-}.sslip.io
SSH: ssh -i ${SSH_KEY%.pub} $VM_USER@$public_ip
EOF
