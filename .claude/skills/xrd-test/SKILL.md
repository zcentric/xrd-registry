---
name: xrd-test
description: Run and debug the test layers (unit, render, e2e on OrbStack k8s + aws-emulator) for an XRD in this registry. Use when testing an XRD, when a registry test fails, or when an XR/MR is not Ready on the local OrbStack cluster.
---

# xrd-test

Layers run in order; stop at the first failing layer and fix it before moving on.
Read the "Testing" section of `AGENTS.md` for what each layer must cover.

**Only ever touch OrbStack's local cluster (context `orbstack`).** Every kubectl call:
`kubectl --context orbstack …` (helm: `--kube-context orbstack`).
Never run a bare `kubectl`.

## 1. Unit — `make test`

pytest, no cluster. Includes `tests/test_xrd_consistency.py`, which fails when
`reference.yaml`, `definition.yaml`, guardrails and docs disagree — read its message,
it names the field/file.

## 2. Render — `make render XRD=<name>`

Runs `function-pythonic render` over `xrds/<name>/examples/*.yaml` and the render
tests. Debug one example by hand:

```bash
.venv/bin/function-pythonic render --debug --render-unknowns --python-path python \
  xrds/<name>/examples/minimal.yaml xrds/<name>/composition.yaml \
  [--observed-resources observed.yaml] [--required-resources required.yaml]
```

Use `--observed-resources` to simulate a live XR (dependency-lost tests) and
`--required-resources` to supply a data-source XR's status.

## 3. e2e — `make e2e XRD=<name>`

Needs `make up install` (OrbStack k8s, context `orbstack`: aws-emulator + Crossplane + providers
+ chart). After Python changes, `make install` again (it re-syncs the ConfigMaps).

When an XR isn't Ready, walk down:

```bash
K="kubectl --context orbstack"
$K get <plural>.platform.zcentric.com -A                 # XR SYNCED/READY
$K describe <kind> <xr> -n <ns>                          # conditions, events, status.message
$K get managed -n <ns>                                   # composed MRs
$K describe <mr-kind> <mr> -n <ns>                       # provider error from the emulator
$K logs -n crossplane-system deploy/crossplane | grep <xr>
$K logs -n crossplane-system -l pkg.crossplane.io/function=function-pythonic   # Python tracebacks
$K logs -n crossplane-system -l pkg.crossplane.io/provider=provider-aws-<svc>
```

Check the emulator directly (from a pod that has the CA and creds, see `hack/`):
`aws s3api get-bucket-policy`, `aws ec2 describe-vpcs`, etc.

## Common causes

| Symptom | Likely cause |
|---------|--------------|
| `x509: certificate is valid for 127.0.0.1` | emulator CA/hostname — see `docs/spike-results.md` for the working endpoint setup |
| MR error `NotImplemented` (501) | aws-emulator doesn't implement that API → record in the XRD's TROUBLESHOOTING.md; mark that e2e assertion `xfail` with the reason, never delete it |
| XR `GuardrailViolation` | the XR sets a locked field to another value, a forbidden value, or a disallowed deletionPolicy; message names the Guardrail |
| XR `GuardrailConflict` / `GuardrailInvalid` | two Guardrails lock one path differently / a Guardrail is broken — `kubectl get guardrails` and read its status |
| function `ModuleNotFoundError: registry…` | ConfigMaps stale → `make install` |
| Data-source XR stuck with old values | rate limit (`status.lastChecked`); wait or lower the interval in the test |
| Resources deleted after a dependency went away | `keep_observed()` not called — a real bug, see AGENTS.md dependencies |
| Everything gone after restart | aws-emulator state is in-memory; `make down up install` |

Never fix a failure by weakening a Guardrail, deleting a test, or pointing at another
cluster. If the cause is an emulator gap, document it and `xfail` with the reason.
