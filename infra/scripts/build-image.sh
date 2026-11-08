#!/usr/bin/env bash
# Build a container image on the cluster host and load it into k3s'
# containerd, so pods can use it without a registry.
#
# Usage: build-image.sh <build-context-dir> <image:tag> [Dockerfile]
set -euo pipefail

context="${1:?build context directory}"
image="${2:?image name, e.g. localhost/name:tag}"
dockerfile="${3:-$context/Dockerfile}"
archive="$(mktemp --suffix=.tar)"
trap 'sudo rm -f "$archive"' EXIT

if ! command -v buildah >/dev/null; then
  sudo apt-get update -qq && sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq buildah
fi

sudo buildah build --layers -f "$dockerfile" -t "$image" "$context"
sudo rm -f "$archive"
sudo buildah push "$image" "docker-archive:$archive:$image"
sudo k3s ctr images import "$archive" >/dev/null
sudo k3s ctr images ls -q | grep -Fx "$image"
