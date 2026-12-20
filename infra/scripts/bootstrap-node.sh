#!/usr/bin/env bash
# Prepare a fresh Ubuntu 24.04 host as the single k3s node, with the same
# tool versions as the home VM. Every download is checked against a pinned
# SHA-256 (no curl | sh installers). Idempotent; run as the admin user.
set -euo pipefail

K3S_VERSION="v1.37.2+k3s1"
K3S_SHA256="265b3ee6a3198ef14033c63ef46cbb32370d83795199fb6d1b01f21575eddbda"
HELM_VERSION="v3.22.1"
HELM_SHA256="896cf63684a42a723d61c980369d6e588330927deb13676ca0d85006dd6da0ea"
UV_VERSION="0.13.7"
UV_SHA256="c5221ff41b7892bfc223543883600125f6a47fe845093e0f5bdff4f359196d83"
NODE_NAME="${NODE_NAME:-mlops}"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

fetch() { # fetch <url> <sha256> <file>
  curl -fsSL --retry 3 -o "$work/$3" "$1"
  echo "$2  $work/$3" | sha256sum -c --quiet -
}

sudo apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
  buildah fuse-overlayfs jq gettext-base git curl rsync dnsutils >/dev/null

if [[ "$(k3s --version 2>/dev/null | head -1)" != *"$K3S_VERSION"* ]]; then
  fetch "https://github.com/k3s-io/k3s/releases/download/${K3S_VERSION//+/%2B}/k3s" "$K3S_SHA256" k3s
  sudo install -m 755 "$work/k3s" /usr/local/bin/k3s
  sudo ln -sf /usr/local/bin/k3s /usr/local/bin/kubectl
fi

sudo install -d -m 755 /etc/rancher/k3s
sudo tee /etc/rancher/k3s/config.yaml >/dev/null <<EOF
node-name: $NODE_NAME
write-kubeconfig-mode: "0600"
EOF
sudo tee /etc/systemd/system/k3s.service >/dev/null <<'EOF'
[Unit]
Description=Lightweight Kubernetes
Documentation=https://k3s.io
Wants=network-online.target
After=network-online.target

[Install]
WantedBy=multi-user.target

[Service]
Type=notify
KillMode=process
Delegate=yes
User=root
LimitNOFILE=1048576
LimitNPROC=infinity
LimitCORE=infinity
TasksMax=infinity
TimeoutStartSec=0
Restart=always
RestartSec=5s
ExecStartPre=-/sbin/modprobe br_netfilter
ExecStartPre=-/sbin/modprobe overlay
ExecStart=/usr/local/bin/k3s server
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now k3s

install -d -m 700 "$HOME/.kube"
for _ in $(seq 1 60); do sudo test -f /etc/rancher/k3s/k3s.yaml && break; sleep 2; done
sudo install -m 600 -o "$(id -u)" -g "$(id -g)" /etc/rancher/k3s/k3s.yaml "$HOME/.kube/config"
grep -q '^KUBECONFIG=' /etc/environment ||
  echo "KUBECONFIG=$HOME/.kube/config" | sudo tee -a /etc/environment >/dev/null
export KUBECONFIG="$HOME/.kube/config"

if [[ "$(helm version --short 2>/dev/null)" != "$HELM_VERSION"* ]]; then
  fetch "https://get.helm.sh/helm-$HELM_VERSION-linux-amd64.tar.gz" "$HELM_SHA256" helm.tgz
  tar -xzf "$work/helm.tgz" -C "$work"
  sudo install -m 755 "$work/linux-amd64/helm" /usr/local/bin/helm
fi

if [[ "$(uv --version 2>/dev/null)" != "uv $UV_VERSION"* ]]; then
  fetch "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-x86_64-unknown-linux-gnu.tar.gz" \
    "$UV_SHA256" uv.tgz
  tar -xzf "$work/uv.tgz" -C "$work"
  sudo install -m 755 "$work/uv-x86_64-unknown-linux-gnu/uv" "$work/uv-x86_64-unknown-linux-gnu/uvx" /usr/local/bin/
fi

kubectl wait --for=condition=Ready "node/$NODE_NAME" --timeout 5m
kubectl -n kube-system rollout status deployment/coredns --timeout 5m
echo "node ready: $(k3s --version | head -1), helm $(helm version --short), $(uv --version)"
