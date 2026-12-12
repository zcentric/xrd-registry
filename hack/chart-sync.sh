#!/usr/bin/env bash
# Copies the Python package and XRD manifests into the chart (Helm can only read files inside it).
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
DST="$ROOT/charts/xrd-registry/files"
rm -rf "$DST" && mkdir -p "$DST/python" "$DST/xrds"
rsync -a --include='*/' --include='*.py' --exclude='*' --prune-empty-dirs "$ROOT/python/registry" "$DST/python/"
for d in "$ROOT"/xrds/*/; do
  n=$(basename "$d"); [[ "$n" == _* ]] && continue
  mkdir -p "$DST/xrds/$n" && cp "$d/definition.yaml" "$d/composition.yaml" "$DST/xrds/$n/"
done
