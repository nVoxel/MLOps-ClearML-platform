#!/usr/bin/env bash
# Build the ClearML k8s glue image on the cluster host and load it into k3s'
# containerd (no registry needed on a single node). Requires buildah.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
IMAGE="${GLUE_IMAGE:-localhost/clearml-k8s-glue:3.0.3}"
archive="$(mktemp --suffix=.tar)"
trap 'sudo rm -f "$archive"' EXIT

if ! command -v buildah >/dev/null; then
  sudo apt-get update -qq && sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq buildah
fi

sudo buildah build --layers -t "$IMAGE" "$REPO_ROOT/infra/images/clearml-k8s-glue"
sudo rm -f "$archive"
sudo buildah push "$IMAGE" "docker-archive:$archive:$IMAGE"
sudo k3s ctr images import "$archive"
sudo k3s ctr images ls -q | grep -F "$IMAGE"
