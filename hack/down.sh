#!/usr/bin/env bash
# Removes only what `make up install` added. Never resets OrbStack's cluster: other work runs there.
source "$(dirname "$0")/lib.sh"

log "registry XRs and managed resources"
for crd in $(k get crd -o name | sed -n 's|.*/\(.*\.platform\.zcentric\.com\)$|\1|p'); do
  k delete "$crd" --all -A --wait --timeout=3m --ignore-not-found || true
done
k get crd -o name | grep -q '\.m\.upbound\.io$' && k delete managed --all -A --wait --timeout=3m || true

log "registry chart, functions, providers"
h uninstall xrd-registry -n crossplane-system --wait 2>/dev/null || true
k delete functions.pkg.crossplane.io,providers.pkg.crossplane.io,deploymentruntimeconfigs.pkg.crossplane.io --all --ignore-not-found --wait --timeout=3m 2>/dev/null || true

log "crossplane and aws-emulator"
h uninstall crossplane -n crossplane-system --wait 2>/dev/null || true
k delete namespace crossplane-system aws-emulator --ignore-not-found --wait --timeout=3m
crds=$(k get crd -o name | grep -E '\.(crossplane\.io|upbound\.io|platform\.zcentric\.com)$' || true)
[[ -n "$crds" ]] && k delete $crds --ignore-not-found
rbac=$(k get clusterrole,clusterrolebinding -o name | grep -E '/crossplane(:|-)' || true)
[[ -n "$rbac" ]] && k delete $rbac --ignore-not-found
log "removed"
