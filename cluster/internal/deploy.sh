#!/usr/bin/env bash
# Deploys the Runehold Ledger (https://internal.runehold.ai, VPN only) from Kasper's machine.
# Page code comes from this folder; the inventory data (manual.json, generated.json) from the PRIVATE repo
# runehold-infrastructure/inventory, so account ids and secret names never land in this public repo.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
inv=${INVENTORY_DIR:-$here/../../../infrastructure/inventory}
ssh_cp="ssh -i $HOME/.ssh/runehold_hetzner -o BatchMode=yes root@10.20.0.2"
kc="KUBECONFIG=/etc/rancher/k3s/k3s.yaml kubectl"
kubectl kustomize "$here" | $ssh_cp "$kc apply -f -"
kubectl create configmap ledger-data -n internal --dry-run=client -o yaml \
  --from-file=manual.json="$inv/manual.json" --from-file=generated.json="$inv/generated.json" \
  | $ssh_cp "$kc apply -f -"
$ssh_cp "$kc -n internal rollout status deploy/ledger --timeout=120s"
