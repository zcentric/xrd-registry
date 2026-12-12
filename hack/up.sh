#!/usr/bin/env bash
# Idempotent: aws-emulator + Crossplane v2 + provider-aws (namespaced MRs) on OrbStack Kubernetes.
# The cluster is shared with other local work: everything lives in aws-emulator / crossplane-system.
source "$(dirname "$0")/lib.sh"

log "aws-emulator"
# OrbStack Kubernetes runs images from the local Docker engine directly (imagePullPolicy: Never).
docker --context orbstack image inspect aws-emulator:local >/dev/null 2>&1 \
  || docker --context orbstack build -t aws-emulator:local "$ROOT/hack/emulator"
k apply -f "$ROOT/hack/emulator/deploy.yaml" >/dev/null
"$ROOT/hack/emulator/certs.sh"

log "crossplane $CROSSPLANE_VERSION"
h repo add crossplane-stable https://charts.crossplane.io/stable >/dev/null 2>&1 || true
h repo update crossplane-stable >/dev/null
h upgrade --install crossplane crossplane-stable/crossplane --version "$CROSSPLANE_VERSION" \
  -n crossplane-system --create-namespace --wait >/dev/null

log "providers"
k apply -f "$ROOT/hack/crossplane/runtimeconfig.yaml" >/dev/null
k apply -f "$ROOT/hack/crossplane/providers.yaml" >/dev/null
k wait providers.pkg.crossplane.io --all --for=condition=Healthy --timeout=10m >/dev/null
k apply -f "$ROOT/hack/crossplane/providerconfig.yaml" >/dev/null

log "ready: context $KCTX"
