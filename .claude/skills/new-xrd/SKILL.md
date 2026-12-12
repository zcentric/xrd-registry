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
  `kubectl --context kind-xrd-registry explain <kind>.<group> --recursive`
  or the provider CRD docs. Prefer the module's type shape.
- `locked` → a guardrail sets it (step 4).
- `unsupported` → reason, e.g. `create_*` toggles (XR existence controls creation),
  inputs that duplicate shared fields (`bucket` → `spec.name`, `tags` → `spec.tags`),
  features the provider has no MR for.

Shared fields replace module inputs: name-like input → `spec.name`, tags → `spec.tags`.
Never drop an input silently. Summarise the counts to the user
(N supported / N locked / N unsupported) and list the unsupported ones with reasons.

## 3b. Data-source XRDs

No module. Ask the user what to look up by and what to publish; propose:
spec = `provider`, `<cloud>.region`, ID **or** tag filters (CEL: at least one);
status = IDs/attributes consumers need + `found`, `lastChecked`, `message`.
`OWNS_RESOURCES = False`, no `deletionPolicy`. Follow the AGENTS.md data-source rules
(exactly-one match, rate limit, preserve status on skip). IAM.md lists the read
actions the function needs.

## 4. Guardrails — the user decides

Propose, don't decide. Present a table: guardrail, kind (`Locked`/`Forbidden`),
what it forces/rejects, why. Start from the obvious security baseline for the
service (no public access, encryption on, TLS only, deletion protection under
`Retain`), plus anything the module itself offers as a security toggle. Ask the
user to approve, drop or add (AskUserQuestion, multiSelect). Also ask whether any
`deletionPolicy` value should be forbidden for this XRD.

Write the approved set to `python/registry/xrds/<name>/guardrails.py`. Every
`locked` variable in reference.yaml must be covered by a `Locked`.

## 5. Generate

```bash
cp -R xrds/_template xrds/<name>
mkdir -p python/registry/xrds/<name>
mv xrds/<name>/python/* python/registry/xrds/<name>/ && rmdir xrds/<name>/python
```

Replace placeholders everywhere: `__KIND__` (Bucket), `__PLURAL__` (buckets),
`__NAME__` (bucket). Then fill in:

- `definition.yaml`: `spec.<cloud>` properties from reference.yaml `supported`;
  CEL rules for each `Forbidden`; remove `deletionPolicy` for data sources.
- `python/registry/xrds/<name>/<cloud>.py`: `compose(c)` builds each MR from
  `c.cloud_spec`, names via `spec.name`, publishes status. No tags, deletion or
  guardrail logic here — the base class does that.
- `examples/minimal.yaml` (only required fields) and `examples/full.yaml`.
- Tests per AGENTS.md "Required tests per XRD": `tests/xrds/test_<name>_render.py`,
  `tests/e2e/test_<name>.py`.
- The four docs from the template sections.
- `charts/xrd-registry/values.yaml`: `xrds.<name>.enabled: true`.
- Root `README.md` XRD table row.

## 6. Test

Use the `xrd-test` skill: `make test` → `make render XRD=<name>` → `make up install`
(if not running) → `make e2e XRD=<name>`. Fix code, not guardrails or tests, when
something fails. Put any aws-emulator gap you hit into TROUBLESHOOTING.md.

## 7. Finish

Walk the AGENTS.md "Definition of done" list, commit (`feat: <Kind> XRD (<cloud>)`),
and tell the user: module + version modelled, counts of supported/locked/unsupported,
guardrails, test results, and any emulator gaps.
