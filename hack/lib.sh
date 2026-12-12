# Sourced by every hack/ script. Only the local kind cluster is ever touched.
set -euo pipefail
CLUSTER=xrd-registry
KCTX=kind-${CLUSTER}
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
CROSSPLANE_VERSION=2.5.0
k() { kubectl --context "$KCTX" "$@"; }
h() { helm --kube-context "$KCTX" "$@"; }
log() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
