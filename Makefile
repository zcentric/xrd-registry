# All cluster work targets OrbStack's local Kubernetes (context `orbstack`) only (see AGENTS.md).
SHELL := bash
PY := .venv/bin/python
XRD ?=

.PHONY: tools up down check-context test render e2e install iam-check

tools:          ## crossplane CLI, helm, Python venv with function-pythonic
	@bash hack/tools.sh

up:             ## aws-emulator + Crossplane + providers on OrbStack k8s (idempotent)
	@bash hack/up.sh

down:           ## remove only what up/install added (never resets the OrbStack cluster)
	@bash hack/down.sh

check-context:  ## fail if anything could reach a cluster other than orbstack
	@bash hack/check-context.sh

test: check-context   ## unit + consistency tests (no cluster)
	@$(PY) -m pytest -q -m "not e2e" $(if $(XRD),-k $(XRD),)

install:        ## sync Python + XRDs into the chart and install it on OrbStack
	@bash hack/chart-sync.sh
	@helm --kube-context orbstack upgrade --install xrd-registry charts/xrd-registry -n crossplane-system --wait -f hack/values-local.yaml
	@kubectl --context orbstack wait functions.pkg.crossplane.io function-pythonic --for=condition=Healthy --timeout=5m >/dev/null
	@kubectl --context orbstack wait xrd --all --for=condition=Established --timeout=2m >/dev/null
	@echo "installed"

render: check-context  ## composition tests via the function harness (no cluster)
	@$(PY) -m pytest -q -m "not e2e" tests/core tests/xrds $(if $(XRD),-k $(XRD),)

e2e: check-context     ## end-to-end on OrbStack k8s + aws-emulator (needs make up install)
	@$(PY) -m pytest -v -p no:warnings -m e2e tests/e2e $(if $(XRD),-k $(XRD),)

iam-check:      ## check xrds/*/iam/*.json against AWS's IAM reference (downloads it; no cluster)
	@$(PY) hack/iamcheck.py xrds/[!_]*/iam/*.json
