# All cluster work targets the local kind cluster `xrd-registry` only (see AGENTS.md).
SHELL := bash
PY := .venv/bin/python
XRD ?=

.PHONY: tools up down check-context test render e2e install

tools:          ## kind, crossplane CLI, Python venv with function-pythonic
	@bash hack/tools.sh

up:             ## kind + aws-emulator + Crossplane + providers (idempotent)
	@bash hack/up.sh

down:
	@bash hack/down.sh

check-context:  ## fail if anything could reach a cluster other than kind-xrd-registry
	@bash hack/check-context.sh

test: check-context   ## unit + consistency tests (no cluster)
	@$(PY) -m pytest -q -m "not e2e" $(if $(XRD),-k $(XRD),)
