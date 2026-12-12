#!/usr/bin/env bash
# Idempotent: kind cluster + aws-emulator + Crossplane v2 + provider-aws (namespaced MRs).
source "$(dirname "$0")/lib.sh"

if ! kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  log "creating kind cluster $CLUSTER"
  PREV_CTX=$(kubectl config current-context 2>/dev/null || true)
  kind create cluster --name "$CLUSTER" --config "$ROOT/hack/kind.yaml"
  # kind switches current-context; put the user's back so nothing else lands on kind by surprise.
  [[ -n "$PREV_CTX" ]] && kubectl config use-context "$PREV_CTX" >/dev/null
fi

log "aws-emulator"
docker image inspect aws-emulator:local >/dev/null 2>&1 || docker build -t aws-emulator:local "$ROOT/hack/emulator"
kind load docker-image aws-emulator:local --name "$CLUSTER" >/dev/null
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
