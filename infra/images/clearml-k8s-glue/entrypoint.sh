#!/bin/bash
# Start the ClearML k8s glue with the environment the clearml-agent Helm chart
# provides (K8S_GLUE_QUEUE, K8S_GLUE_MAX_PODS, K8S_GLUE_EXTRA_ARGS and the
# CLEARML_API_* settings). Unlike the upstream entrypoint it neither upgrades
# the agent at start nor echoes the API credentials into the pod log.
set -euo pipefail

: "${K8S_GLUE_QUEUE:?K8S_GLUE_QUEUE is required}"

args=(--queue "$K8S_GLUE_QUEUE")
if [[ -n "${K8S_GLUE_MAX_PODS:-}" ]]; then
  args+=(--max-pods "$K8S_GLUE_MAX_PODS")
fi
# shellcheck disable=SC2206  # intentional word splitting of extra CLI flags
args+=(${K8S_GLUE_EXTRA_ARGS:-})

exec python3 /root/k8s_glue_example.py "${args[@]}"
