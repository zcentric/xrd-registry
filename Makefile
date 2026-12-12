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

install:        ## sync Python + XRDs into the chart and install it on kind
	@bash hack/chart-sync.sh
	@helm --kube-context kind-xrd-registry upgrade --install xrd-registry charts/xrd-registry -n crossplane-system --wait
	@kubectl --context kind-xrd-registry wait functions.pkg.crossplane.io function-pythonic --for=condition=Healthy --timeout=5m >/dev/null
	@kubectl --context kind-xrd-registry wait xrd --all --for=condition=Established --timeout=2m >/dev/null
	@echo "installed"

render: check-context  ## composition tests via the function harness (no cluster)
	@$(PY) -m pytest -q -m "not e2e" tests/core tests/xrds $(if $(XRD),-k $(XRD),)

e2e: check-context     ## end-to-end on kind + aws-emulator (needs make up install)
	@$(PY) -m pytest -q -m e2e tests/e2e $(if $(XRD),-k $(XRD),)
