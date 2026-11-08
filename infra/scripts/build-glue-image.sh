#!/usr/bin/env bash
# Build the ClearML k8s glue image (see infra/images/clearml-k8s-glue).
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
"$REPO_ROOT/infra/scripts/build-image.sh" \
  "$REPO_ROOT/infra/images/clearml-k8s-glue" "${GLUE_IMAGE:-localhost/clearml-k8s-glue:3.0.3}"
