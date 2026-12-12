---
name: add-cloud
description: Add another cloud (gcp, azure, aws) to an existing XRD in this registry, e.g. "I now want a google bucket", "add GCP to Bucket", "support azure for Database".
---

# add-cloud

Adds a `spec.<cloud>` block and `<cloud>.py` to an existing XRD. Read `AGENTS.md`
first. Shared fields (`name`, `tags`, `deletionPolicy`) are **not** redefined —
they must keep the same meaning on the new cloud.

## 1. Confirm the target

Find the XRD in `xrds/`. If it doesn't exist, use `new-xrd` instead. If the cloud is
already in `CLOUDS`, stop and say so. Read its `reference.yaml`, `guardrails.py`,
README and existing `<cloud>.py` so the new cloud matches its behaviour.

Bootstrap for the new cloud if needed (once per cloud, ask the user first): the
provider family (e.g. Upbound provider-gcp v2 namespaced MRs) in
`hack/crossplane/providers.yaml`, a `ClusterProviderConfig` `default` for it, and a
local test story. There is no emulator for every cloud — if none exists, agree with
the user that e2e for that cloud is render-only and record that in TROUBLESHOOTING.md.

## 2. Ask for the reference module

Ask the user which module to model for the new cloud. Offer search results so they
can pick:

```bash
curl -s "https://registry.terraform.io/v1/modules/search?q=<query>&provider=<cloud>&limit=10" \
  | jq -r '.modules[] | [.id, .downloads, .description] | @tsv'
```

(`terraform-google-modules/*` / `Azure/*` first, marked Recommended.) Pull inputs
exactly as in `new-xrd` step 2.

## 3. Map variables

Same rules as `new-xrd` step 3a, into a new `clouds.<cloud>` section of
`reference.yaml`. Then confirm with the user how shared fields map on this cloud,
for example:

- `spec.name` → GCS bucket name (global namespace!) / resource name
- `spec.tags` → GCP **labels** (lowercase keys/values, 63 chars) — say how invalid
  keys are handled (reject via CEL vs. normalise) and let the user choose
- `deletionPolicy` → which deletion-protection/force flags the service has

## 4. Guardrails parity

Every guardrail on the existing cloud must have an equivalent on the new one, or a
written reason in `guardrails.py` why it can't. Propose the new cloud's list as a
table next to the existing one (e.g. AWS "block public access" ↔ GCS
`publicAccessPrevention: enforced` + uniform bucket-level access; AWS "deny
non-HTTPS" ↔ GCS is HTTPS-only by design → note, no MR needed). The user approves.

## 5. Change the XRD

- `definition.yaml`: add `<cloud>` to the `provider` enum, add the
  `self.provider != '<cloud>' || has(self.<cloud>)` CEL rule, add the `<cloud>`
  properties, add CEL rules for new `Forbidden`s.
- `python/registry/xrds/<name>/<cloud>.py` with `compose(c)`; register it in
  `CLOUDS` and `GUARDRAILS` in `__init__.py`.
- `examples/minimal-<cloud>.yaml`, `examples/full-<cloud>.yaml`.
- Docs: add a `<cloud>` section to README (resources composed), USAGE (field
  reference + examples), IAM (permissions on that cloud), TROUBLESHOOTING.

## 6. Test and finish

Run the `xrd-test` skill for the XRD; the existing cloud's tests must still pass
unchanged. Commit (`feat: <Kind> XRD adds <cloud>`) and report module modelled,
counts, guardrail parity, test results.
