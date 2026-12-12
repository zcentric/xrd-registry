#!/usr/bin/env bash
# Fails if any script/test could talk to a cluster other than OrbStack's (context `orbstack`).
cd "$(dirname "$0")/.."
# shell: a kubectl/helm command at the start of a statement; python: in an argv list
sh_cmd='(^[[:space:]]*|[;&|(`]|\$\(|then |do |@)[[:space:]]*(kubectl|helm)[[:space:]]'
py_cmd='["'"'"'](kubectl|helm)["'"'"'],'
ok='helm template|helm["'"'"'], *["'"'"']template|kubectl["'"'"',]* *["'"'"']?(--context|config (current-context|use-context|view))|helm (--kube-context|repo )'
bad=$( { grep -rnE "$sh_cmd" Makefile hack --include='*.sh' --include=Makefile 2>/dev/null
         grep -rnE "$py_cmd" tests python hack --include='*.py' 2>/dev/null; } \
       | grep -vE '^[^:]+:[0-9]+:[[:space:]]*#' | grep -vE "$ok" || true)
# any explicit context must be orbstack (or $KCTX, which lib.sh pins to orbstack)
wrong=$(grep -rnoE -- '--(kube-)?context[= ]+["'"'"']?[^ "'"'"',)]+' Makefile hack tests python .claude xrds AGENTS.md \
          --include='*.sh' --include=Makefile --include='*.py' --include='*.md' 2>/dev/null \
        | grep -vE -- '--(kube-)?context[= ]+["'"'"']?(orbstack|\$KCTX|\$\{KCTX\}|"\$KCTX")' || true)
if [[ -n "$bad$wrong" ]]; then
  echo "cluster calls without an explicit orbstack context:" >&2
  printf '%s\n' "$bad" "$wrong" | sed '/^$/d' >&2
  exit 1
fi
echo "check-context: ok"
