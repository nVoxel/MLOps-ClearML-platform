#!/usr/bin/env bash
# Stop paying for the cloud node: delete the VM (its boot disk goes with it),
# the reserved static IP and the security group created by create-vm.sh.
# Disk snapshots are listed, not deleted.
#
#   delete-vm.sh          ask for confirmation
#   delete-vm.sh --stop   only stop the VM (disk and IP keep being billed)
set -euo pipefail

VM_NAME="${VM_NAME:-mlops}"

if [[ "${1:-}" == --stop ]]; then
  yc compute instance stop "$VM_NAME"
  exit 0
fi

read -r -p "Delete VM $VM_NAME, its disk, IP $VM_NAME-ip and group $VM_NAME-sg? [y/N] " answer
[[ "$answer" == y ]] || exit 1

yc compute instance delete "$VM_NAME" 2>/dev/null || true
yc vpc address delete "$VM_NAME-ip" 2>/dev/null || true
yc vpc security-group delete "$VM_NAME-sg" 2>/dev/null || true
echo "Remaining snapshots (billed until deleted):"
yc compute snapshot list
