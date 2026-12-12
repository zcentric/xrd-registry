# Sourced by every hack/ script. Only OrbStack's local Kubernetes (context `orbstack`) is ever touched.
set -euo pipefail
KCTX=orbstack
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
CROSSPLANE_VERSION=2.5.0
k() { kubectl --context "$KCTX" "$@"; }
h() { helm --kube-context "$KCTX" "$@"; }
log() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }

# Refuse to run unless `orbstack` is OrbStack's own local API server.
guard() {
  orbctl status 2>/dev/null | grep -qx Running || { echo "OrbStack is not running (orbctl start)" >&2; exit 1; }
  local cluster server
  cluster=$(kubectl config view -o jsonpath="{.contexts[?(@.name==\"$KCTX\")].context.cluster}")
  server=$(kubectl config view -o jsonpath="{.clusters[?(@.name==\"$cluster\")].cluster.server}")
  [[ "$server" =~ ^https://(127\.0\.0\.1|localhost): ]] || {
    echo "context $KCTX points at '$server', not OrbStack's local API; refusing" >&2; exit 1; }
}
guard
