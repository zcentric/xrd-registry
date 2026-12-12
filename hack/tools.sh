#!/usr/bin/env bash
# Local tooling: kind, crossplane CLI, Python 3.15 venv with function-pythonic v0.7.1.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PYTHONIC_VERSION=v0.7.1   # must match the Function package in charts/xrd-registry
for t in kind crossplane helm jq yq; do command -v $t >/dev/null || brew install $t; done
command -v python3.15 >/dev/null || brew install python@3.15
[[ -x "$ROOT/.venv/bin/python" ]] || python3.15 -m venv "$ROOT/.venv"
"$ROOT/.venv/bin/pip" install -q pytest boto3 pyyaml jsonschema grpcio-tools==1.86.0
MARK="$ROOT/.venv/.function-pythonic-version"   # source builds report version 0.0.0
if [[ "$(cat "$MARK" 2>/dev/null)" != "$PYTHONIC_VERSION" ]]; then
  # v0.7.1 isn't on PyPI and its git tree lacks the generated protobuf code: build it.
  SRC=$(mktemp -d); trap 'rm -rf "$SRC"' EXIT
  git clone -q --depth 1 --branch "$PYTHONIC_VERSION" https://github.com/crossplane-contrib/function-pythonic "$SRC" 2>/dev/null
  (cd "$SRC" && "$ROOT/.venv/bin/python" -m grpc_tools.protoc --proto_path=src --python_out=src \
     --grpc_python_out=src crossplane/pythonic/proto/v1/run_function.proto)
  "$ROOT/.venv/bin/pip" install -q "$SRC"
  echo "$PYTHONIC_VERSION" > "$MARK"
fi
echo "tools: ok"
