#!/usr/bin/env bash
# One-time move of the platform state from one node to another, streamed
# through this machine over SSH (nothing is stored here, nothing keeps
# running afterwards).
#
#   migrate-state.sh secrets <src> <dst>
#       copy ~/.mlops-secrets; run before deploy-clearml.sh on <dst>, so the
#       new server uses the same keys and company id as the data
#   migrate-state.sh data <src> <dst>
#       copy the MongoDB, Elasticsearch and file server volumes; ClearML must
#       already be installed on <dst>. Both sides' ClearML is stopped for the
#       copy and started again afterwards. Then run rewrite-addresses.sh on
#       <dst>.
#
# <src>, <dst>: SSH destinations (alias or user@host); extra ssh options in
# SSH_OPTS, e.g. SSH_OPTS="-i ~/.ssh/mlops_vm".
set -euo pipefail

usage() { sed -n '2,17p' "$0" >&2; exit 1; }
[[ $# == 3 ]] || usage
cmd="$1" src="$2" dst="$3"
read -r -a ssh_opts <<<"${SSH_OPTS:-}"
on_src() { ssh "${ssh_opts[@]}" "$src" "$@"; }
on_dst() { ssh "${ssh_opts[@]}" "$dst" "$@"; }

NAMESPACE=clearml
PVCS=(clearml-mongodb clearml-elastic-master-clearml-elastic-master-0 clearml-fileserver-data)
REPLICAS_FILE=.mlops-migrate-replicas

copy_secrets() {
  if on_dst 'test -e ~/.mlops-secrets' && [[ "${FORCE:-}" != 1 ]]; then
    echo "$dst already has ~/.mlops-secrets; set FORCE=1 to overwrite" >&2
    exit 1
  fi
  on_src 'tar -C ~ -cf - .mlops-secrets' | on_dst 'umask 077; tar -C ~ -xpf -'
  on_dst 'chmod 700 ~/.mlops-secrets; ls ~/.mlops-secrets | wc -l | xargs echo "files copied:"'
}

stop_clearml() { # remember replica counts, then scale everything in the namespace to 0
  local side="$1"
  "$side" "kubectl -n $NAMESPACE get deploy,sts -o jsonpath='{range .items[*]}{.kind} {.metadata.name} {.spec.replicas}{\"\\n\"}{end}' > ~/$REPLICAS_FILE
    kubectl -n $NAMESPACE scale deploy,sts --all --replicas=0 >/dev/null
    kubectl -n $NAMESPACE wait --for=delete pod --all --timeout=5m >/dev/null 2>&1 || true"
}

start_clearml() {
  local side="$1"
  "$side" "while read -r kind name replicas; do
      kubectl -n $NAMESPACE scale \"\$kind/\$name\" --replicas=\"\$replicas\" >/dev/null
    done < ~/$REPLICAS_FILE && rm ~/$REPLICAS_FILE"
}

volume_path() { # volume_path <side> <pvc>
  "$1" "kubectl get pv -o jsonpath='{range .items[?(@.spec.claimRef.name==\"$2\")]}{.spec.hostPath.path}{.spec.local.path}{end}'"
}

copy_data() {
  stop_clearml on_src
  stop_clearml on_dst
  # Restart both sides even if a copy step fails.
  trap 'start_clearml on_src; start_clearml on_dst' EXIT
  for pvc in "${PVCS[@]}"; do
    from="$(volume_path on_src "$pvc")"
    to="$(volume_path on_dst "$pvc")"
    for path in "$from" "$to"; do
      [[ "$path" == /var/lib/rancher/k3s/storage/pvc-* ]] || {
        echo "unexpected volume path for $pvc: '$path'" >&2
        exit 1
      }
    done
    echo "copying $pvc ($(on_src "sudo du -sh '$from' | cut -f1"))"
    on_dst "sudo find '$to' -mindepth 1 -delete"
    on_src "sudo tar -C '$from' --numeric-owner -cpzf - ." |
      on_dst "sudo tar -C '$to' --numeric-owner -xpzf -"
  done
  trap - EXIT
  start_clearml on_src
  start_clearml on_dst
  on_dst "kubectl -n $NAMESPACE wait --for=condition=Ready pod --all --timeout=10m >/dev/null && echo 'ClearML on $dst is ready'"
}

case "$cmd" in
  secrets) copy_secrets ;;
  data) copy_data ;;
  *) usage ;;
esac
