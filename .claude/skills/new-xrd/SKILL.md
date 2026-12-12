---
name: new-xrd
description: Create a new Crossplane XRD in this registry from a reference Terraform module (or as a data-source lookup). Use when asked to make/add/create an XRD, e.g. "make an S3 bucket XRD", "I need an RDS XRD", "add a VPC lookup".
---

# new-xrd

Builds one XRD end to end following `AGENTS.md`. Read `AGENTS.md` first; it is the
rulebook. This skill is the procedure.

## 0. Bootstrap check

Apply the AGENTS.md "Bootstrap rule": if `Makefile`/`hack/`, `python/registry/core/`
or `charts/xrd-registry/` is missing, build it from the plan task named there,
commit, then continue. Tell the user you are doing this — it is the slow first run.

## 1. Pin down what and where

From the request get: the concept (bucket, database, queue…), the cloud (default
`aws`), and whether it **creates** things or **looks up** existing things
(→ data source, kind `<Thing>Lookup`, skip to step 3b).

If an XRD for the concept already exists in `xrds/`, stop: this is `add-cloud`
(different cloud) or an edit (same cloud). Say so.

Pick the name: Kind PascalCase singular (`Bucket`, `Database`), dir lowercase
(`xrds/bucket`). The Kind is cloud-neutral — never `S3Bucket`.

## 2. Find the reference module

```bash
curl -s "https://registry.terraform.io/v1/modules/search?q=<query>&provider=<cloud>&limit=10" \
  | jq -r '.modules[] | [.id, .downloads, .verified, .description] | @tsv'
```

Show the top 3–4 (id, downloads, one-line description) with AskUserQuestion; put
the most-downloaded official-looking one (`terraform-aws-modules/*`,
`terraform-google-modules/*`) first marked "(Recommended)". The user may name a
different module — accept any registry id.

Then pull its inputs at the chosen version:

```bash
curl -s "https://registry.terraform.io/v1/modules/<ns>/<name>/<provider>/<version>" \
  | jq '.root.inputs[] | {name, type, default, required, description}'
```

## 3a. Map variables (resource XRDs)

For every input, decide one status and write it into `xrds/<name>/reference.yaml`
(format in AGENTS.md):

- `supported` → camelCase field under `spec.<cloud>`, with the MR + field it maps
  to (`mrField`). Find MR fields with
  `kubectl --context orbstack explain <kind>.<group> --recursive`
  or the provider CRD docs. Prefer the module's type shape.
- `unsupported` → reason, e.g. `create_*` toggles (XR existence controls creation),
  inputs that duplicate shared fields (`bucket` → `spec.name`, `tags` → `spec.tags`),
  features the provider has no MR for.

Shared fields replace module inputs: name-like input → `spec.name`, tags → `spec.tags`.
Never drop an input silently. Summarise the counts to the user
(N supported / N unsupported) and list the unsupported ones with reasons.

## 3b. Data-source XRDs

No module. Ask the user what to look up by and what to publish; propose:
spec = `provider`, `<cloud>.region`, ID **or** tag filters (CEL: at least one);
status = IDs/attributes consumers need + `found`, `lastChecked`, `message`.
`OWNS_RESOURCES = False`, no `deletionPolicy`. Follow the AGENTS.md data-source rules
(exactly-one match, rate limit, preserve status on skip). IAM.md lists the read
actions the function needs.

## 4. Suggested baseline Guardrail — the platform team decides

Guardrails are not part of the XRD; the platform team deploys `Guardrail` resources
(AGENTS.md "Guardrails"). Do not ask the user to approve guardrails and do not
hard-code any. Instead write `xrds/<name>/examples/guardrail-baseline.yaml`: a
`Guardrail` targeting the new kind with the obvious security baseline for the
service, expressed as consumer paths — e.g. for S3: public-access-block inputs
`locked: true`, `objectOwnership: BucketOwnerEnforced`, deny-insecure-transport and
latest-TLS policy inputs `locked: true`, encryption `defaults`, public ACLs
`forbidden`. Mention in README that it is a suggestion, not installed.

## 5. Generate

```bash
cp -R xrds/_template xrds/<name>
mkdir -p python/registry/xrds/<name>
mv xrds/<name>/python/* python/registry/xrds/<name>/ && rmdir xrds/<name>/python
```

Replace placeholders everywhere: `__KIND__` (Bucket), `__PLURAL__` (buckets),
`__NAME__` (bucket). Then fill in:

- `definition.yaml`: `spec.<cloud>` properties from reference.yaml `supported`,
  generated with `hack/tfschema.py <inputs.json> xrds/<name>/reference.yaml <cloud>`
  (no schema defaults; CEL rules for cross-field requirements the module enforces);
  remove `deletionPolicy` for data sources.
- `python/registry/xrds/<name>/<cloud>.py`: `compose(c)` builds each MR from
  `c.cloud_spec` (already has Guardrail defaults/locks applied), names via
  `spec.name`, publishes status. No tags, deletion or guardrail logic here — the
  base class does that. Put the module defaults in `MODULE_DEFAULTS`
  (`hack/tfschema.py … defaults`) and mirror the module's resource conditions.
  Reference: `python/registry/xrds/bucket/aws.py`.
- `iam/provider-policy.json` (resource XRDs): every action the providers call, scoped by the
  `managed-by` tag per AWS's rules in AGENTS.md "Provider IAM". Find which actions honour tag keys
  with `make iam-check` (it reports conditions an action ignores). Reference:
  `xrds/cache/iam/provider-policy.json`.
- `examples/minimal.yaml` (only required fields) and `examples/full.yaml`.
- Tests per AGENTS.md "Required tests per XRD": `tests/xrds/test_<name>_render.py`,
  `tests/e2e/test_<name>.py`.
- The four docs from the template sections.
- `charts/xrd-registry/values.yaml`: `xrds.<name>.enabled: true`.
- Root `README.md` XRD table row.

## 6. Test

Use the `xrd-test` skill: `make test` → `make render XRD=<name>` → `make up install`
(if not running) → `make e2e XRD=<name>`. Fix code, not tests, when something
fails. Put any aws-emulator gap you hit into TROUBLESHOOTING.md.

## 7. Finish

Walk the AGENTS.md "Definition of done" list, commit (`feat: <Kind> XRD (<cloud>)`),
and tell the user: module + version modelled, counts of supported/unsupported,
what the suggested baseline Guardrail contains, test results, and any emulator gaps.
