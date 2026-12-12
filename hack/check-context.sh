#!/usr/bin/env bash
# Fails if any script/test could talk to a cluster other than kind-xrd-registry.
cd "$(dirname "$0")/.."
# shell: a kubectl/helm/kind command at the start of a statement; python: in an argv list
sh_cmd='(^[[:space:]]*|[;&|(`]|\$\(|then |do |@)[[:space:]]*(kubectl|helm|kind)[[:space:]]'
py_cmd='["'"'"'](kubectl|helm|kind)["'"'"'],'
ok='helm template|helm["'"'"'], *["'"'"']template|kubectl["'"'"',]* *(--context|config (current-context|use-context))|helm (--kube-context|repo )|kind (create|delete|load|get)[^#]*--name|kind get clusters'
bad=$( { grep -rnE "$sh_cmd" Makefile hack --include='*.sh' --include=Makefile 2>/dev/null
         grep -rnE "$py_cmd" tests python hack --include='*.py' 2>/dev/null; } \
       | grep -vE '^[^:]+:[0-9]+:[[:space:]]*#' | grep -vE "$ok" || true)
if [[ -n "$bad" ]]; then
  echo "cluster calls without an explicit kind-xrd-registry context:" >&2
  echo "$bad" >&2
  exit 1
fi
echo "check-context: ok"
