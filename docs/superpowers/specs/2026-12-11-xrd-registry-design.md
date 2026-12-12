# XRD Registry — Design

Date: 2026-12-11
Status: approved 2026-12-11

## Intent

A registry of Crossplane XRDs that a platform team owns and app teams consume.
An app team drops a short XR into their Helm chart (`name`, `provider: aws`, a few
`aws:` knobs); the backend composes the full, policy-compliant set of cloud
resources. The platform team bakes non-negotiable policy (e.g. S3 must deny
non-HTTPS, buckets can never be public) into the XRD so consumers cannot turn it off.

The registry grows by asking Claude: "make an S3 bucket XRD" → Claude finds
reference Terraform modules, asks which to model, and generates the XRD, composition,
tests and docs. Later "add GCP to Bucket" → Claude asks for a reference GCP module
and adds a `gcp:` block to the same XRD.

## Goals

- One XRD per concept (Bucket, Database, …), cross-cloud via `spec.provider` + one
  block per cloud (`spec.aws`, later `spec.gcp`).
- Shared/common fields live directly under `spec` and mean the same thing on every
  cloud (e.g. `spec.name` names every composed resource; tags/labels are shared).
- Per-cloud blocks expose the full variable surface of a reference Terraform module
  (the module is a **reference for the schema**, it is never run).
- Platform guardrails that consumers cannot override.
- Data-source XRDs that read existing infrastructure and publish it in `status`;
  other XRDs depend on them by name (e.g. Database → VpcLookup).
- Every XRD documented: README.md, IAM.md, USAGE.md, TROUBLESHOOTING.md.
- AGENTS.md (+ CLAUDE.md pointing at it) and Claude skills that encode how to add an
  XRD and how to add a cloud to an existing XRD.
- Everything testable locally: kind cluster + AWS emulator, no real AWS account.

## Non-goals

- Running Terraform/OpenTofu (no provider-terraform/opentofu).
- GCP/Azure implementations now — the shape must allow them; only AWS is built.
- Rust. (Dropped by decision; composition logic is Python.)
- Publishing to a public registry, CI/CD pipelines, release automation.

## Anti-goals (would be failure even if it "works")

- A consumer can set a locked field (e.g. public ACL, disable HTTPS-only) and it
  takes effect.
- Guardrail logic copied per XRD so policy drifts between XRDs.
- Any script touching a kubectl context other than the local kind cluster.
- A cloud block that silently ignores module variables: every variable of the
  reference module is either supported, locked, or listed as unsupported with a reason.

## Constraints

- Crossplane **v2**: XRDs are `apiextensions.crossplane.io/v2`, `scope: Namespaced`,
  no claims. Consumers create XRs directly in their namespace (fits Helm).
- Composition engine: `crossplane-contrib/function-pythonic` **v0.7.1**
  (`xpkg.crossplane.io/crossplane-contrib/function-pythonic:v0.7.1`).
- AWS managed resources: Upbound provider-family-aws, namespaced v2 MRs
  (`*.aws.m.upbound.io`), sub-providers only as needed (s3, ec2, rds).
- Local runtime: kind cluster named `xrd-registry`. All tooling passes
  `--context kind-xrd-registry` explicitly; never relies on current-context
  (the user's default context points at a real cluster).
- Must run on macOS (darwin, Docker Desktop). kind, crossplane CLI and the emulator
  are not installed yet; `make tools` installs them via brew/pip.

## Approaches considered

1. **Rust composition function + Rust-derived XRD schemas.** Original ask; dropped
   by the user in favour of function-pythonic.
2. **Terraform module executed via provider-opentofu.** Rejected: the user wants the
   module as a schema reference only, with native Crossplane MRs.
3. **function-pythonic, all Python inline per Composition** (current `xrd-designer`
   skill style). Self-contained, but guardrail/shared-spec code duplicated in every
   composition → policy drift.
4. **function-pythonic, separate Composition per cloud.** Rejected: composition
   selection would live outside `spec.provider`; Helm charts would have to know it.
5. **function-pythonic + shared Python package, Compositions reference classes by
   dotted path — CHOSEN.** One place for common spec, guardrails and data-source
   helpers; per-XRD per-cloud renderers; unit-testable with pytest and
   `function-pythonic render`. Cost: XRDs share a package, so package and
   compositions version together (one Helm chart release ships both).

## Design

### Repository layout

```
AGENTS.md                     # how to work in this repo (source of truth)
CLAUDE.md                     # "@AGENTS.md"
Makefile                      # tools, up, down, test, render, e2e
.claude/skills/
  new-xrd/SKILL.md            # create an XRD from a reference TF module
  add-cloud/SKILL.md          # add a cloud block to an existing XRD
  xrd-test/SKILL.md           # run unit/render/e2e for one XRD, read failures
python/registry/
  core/
    base.py                   # RegistryComposite(BaseComposite): provider dispatch,
                              #   common naming/tags, guardrail enforcement, status
    guardrails.py             # Guardrail engine (evaluates Guardrail XRs)
    datasource.py             # rate-limited lookup helper for data-source XRDs
    naming.py, tags.py
  xrds/
    guardrail/__init__.py     # Guardrail XR self-validation
    bucket/{__init__.py, aws.py}
    vpclookup/{__init__.py, aws.py}
    database/{__init__.py, aws.py}
  tests/                      # pytest: per XRD, per cloud, guardrail tests
xrds/<name>/
  definition.yaml             # XRD (hand-maintained, generated by the skill)
  composition.yaml            # one Composition, one pythonic step → class path
  reference.yaml              # which TF module/version each cloud block models,
                              #   variable → field mapping, locked & unsupported vars
  examples/{minimal,full}.yaml
  README.md IAM.md USAGE.md TROUBLESHOOTING.md
charts/xrd-registry/          # Helm chart: XRDs, Compositions, python ConfigMaps,
                              #   per-XRD enable toggles
hack/                         # kind config, emulator manifests, install scripts,
                              #   e2e fixtures (e.g. seed a VPC in the emulator)
docs/superpowers/specs/       # design docs
```

### XR shape (Bucket example)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Bucket
metadata: { name: assets, namespace: team-a }
spec:
  name: team-a-assets          # shared: names every composed resource
  provider: aws                # enum: [aws]  (gcp added later)
  tags: { team: a }            # shared: tags on AWS, labels on GCP
  aws:
    region: us-east-1
    versioning: { enabled: true }
    lifecycleRules: [...]
    # ...every supported variable of the reference module, camelCased
```

- `spec.provider` is required; the XRD uses CEL (`x-kubernetes-validations`) to
  require `spec.aws` when `provider == aws` (and the matching block per cloud).
- Variable naming: TF snake_case → camelCase; nesting/types follow the module's
  variable types. Defaults come from the module unless a guardrail overrides them.

### Composition flow

One Composition per XRD, one pipeline step:

```yaml
input:
  apiVersion: pythonic.fn.crossplane.io/v1alpha1
  kind: Composite
  composite: registry.xrds.bucket.Bucket
```

`RegistryComposite.compose()`:
1. Validate common spec; compute names/tags.
2. Evaluate matching Guardrails against the consumer spec (reject on violation),
   build effective spec (defaults ← consumer ← locked).
3. Dispatch to `aws.compose(self)` (or `gcp`) based on `spec.provider`.
4. Publish status (`status.aws.arn`, `status.id`, `status.ready`, `status.message`).

Python is shipped to the function via ConfigMaps labelled
`function-pythonic.package` (function runs with `--packages-configmaps`). The Helm
chart generates those ConfigMaps from `python/registry/`.

### Guardrails (revised 2026-12-11)

User decision: the **platform team decides guardrails by deploying them**, not by
editing XRD code. Guardrails are a cluster-scoped `Guardrail` XRD in the registry;
full contract in `AGENTS.md` "Guardrails". Summary:

- `spec.target.kind`, optional `namespaceSelector`; `locked` (consumer paths →
  value), `defaults`, `forbidden` (path → values), `deletionPolicy.allowed/default`,
  `exceptions` (regex on `spec.name` + optional namespaces → list of keys to ignore,
  with a reason).
- **Always reject** (user decision): a consumer value that differs from a lock, a
  forbidden value, or a disallowed deletionPolicy → `GuardrailViolation`, XR not
  synced; existing resources untouched. Never silently overridden.
- Locks are expressed in consumer field paths. Since every module input is in the
  schema, anything the module offers (e.g. `attachDenyInsecureTransportPolicy`) can
  be locked; the XRD schema no longer hides fields.
- Invalid/conflicting Guardrails fail closed.
- Org tags stay fixed in code.
- Each XRD ships a suggested `examples/guardrail-baseline.yaml`, not installed.

### Accounts and credentials

Crossplane works in the same AWS account it runs in (user decision). One
cluster-scoped `ClusterProviderConfig` named `default`, using the provider pods' own
identity (IRSA/Pod Identity in real clusters, emulator credentials locally). XRs do
not choose an account or ProviderConfig. Data-source lookups use the function pod's
own identity in the same account. Multi-account is out of scope.

### Deletion behaviour (shared field)

Every XRD that creates resources has a shared `spec.deletionPolicy` (user decision,
three options):

| Value | While it lives | When the XR is deleted |
|-------|----------------|------------------------|
| `Delete` | AWS deletion protection off | Resources are deleted in AWS. Deletion fails safely if AWS refuses (e.g. non-empty bucket). |
| `Retain` | AWS deletion protection **on** where the service has it (RDS) | Resources are **not** deleted: MRs use `managementPolicies` without `Delete` (orphaned in AWS). |
| `Force` | AWS deletion protection off | Resources are deleted and obstacles bypassed: S3 `forceDestroy` (objects deleted), RDS skips final snapshot. |

- Default is `Retain` (safest); a platform guardrail can change the default or
  forbid values per XRD (e.g. forbid `Force` on Database).
- Constraint: Crossplane runs no composition logic at delete time, so a `Retain`
  resource cannot flip itself to deletable while being deleted. To delete a
  protected resource: change to `Force` (or `Delete`), let it reconcile, then delete
  the XR (Helm: `helm upgrade` then `helm uninstall`). USAGE.md documents this.
- `Delete` on RDS takes a final snapshot; `Force` does not.
- Data-source XRDs have no `deletionPolicy` (they own nothing).

### Data sources and dependencies

- Data-source XRDs (e.g. `VpcLookup`) create **no** managed resources. The function
  looks up existing infra by filters (e.g. VPC by `Name` tag) using boto3 in the
  function (installed via `--pip-install boto3`), rate-limited via
  `status.lastChecked`, and publishes `status.vpcId`, `status.subnetIds`,
  `status.cidr`, etc.
- Rationale for boto3 over observe-only MRs: observe-only MRs need the resource ID
  up front, which defeats a lookup.
- Consumers reference a data source by name in the same namespace:
  `spec.aws.network.vpcLookupRef.name: main`. The consumer function reads it via
  `self.requireds` (Crossplane v2 required resources), and stays not-ready with a
  clear `status.message` until the lookup has published its data.
- Database guardrails (proposed, locked; confirmed with the user when the skill
  builds Database): storage encryption on, never publicly accessible, master
  password managed by AWS Secrets Manager; endpoint, port and secret ARN published
  to a connection Secret in the XR's namespace.
- The function pod therefore needs AWS read credentials; IAM.md for each data
  source lists the exact actions (e.g. `ec2:DescribeVpcs`, `ec2:DescribeSubnets`).
  Locally, credentials are dummy and the endpoint points at the emulator.

### First XRDs (scope of v1)

1. **Bucket** (AWS/S3), modelled on `terraform-aws-modules/s3-bucket/aws` (version
   pinned in `reference.yaml` at build time).
2. **VpcLookup** (data source, AWS).
3. **Database** (AWS/RDS), modelled on `terraform-aws-modules/rds/aws`; depends on
   VpcLookup for VPC/subnets. Proves the dependency pattern.

### Local environment

`make up`:
1. kind cluster `xrd-registry`.
2. AWS emulator: **aws/aws-emulator** (user's choice; free, CC0). No prebuilt image:
   build from the documented Dockerfile (amazonlinux 2023 + RPM, x86_64/aarch64),
   run in-cluster as a Deployment on port 9297, telemetry off. It serves HTTPS with
   a self-signed CA and generates its own credentials at startup; a bootstrap job
   copies `emulator_credentials` + `ca.pem` into Secrets. Provider pods and the
   function pod get the CA via DeploymentRuntimeConfig (`SSL_CERT_FILE` /
   `AWS_CA_BUNDLE`); ProviderConfig uses endpoint override + S3 path-style.
   State is in memory only (lost on restart), which is fine for tests.
   **Risk → first plan task is a spike:** the cert may only be valid for
   `127.0.0.1`, which breaks an in-cluster hostname; per-service depth for S3
   policy/PAB, EC2 tag filters and RDS is unpublished. The spike proves
   provider-aws ↔ emulator for one bucket + one VPC + one DB instance before any
   XRD work, and records gaps in each XRD's TROUBLESHOOTING.md.
   The emulator does not evaluate IAM/resource policies, so e2e asserts the
   *configuration* guardrails produce (policy document present, PAB flags on), not
   enforcement.
3. Crossplane v2 via Helm.
4. function-pythonic v0.7.1 with a DeploymentRuntimeConfig
   (`--packages-configmaps`, `--pip-install boto3`, emulator endpoint env).
5. provider-aws-{s3,ec2,rds} + ProviderConfig with endpoint override → emulator.
6. `helm install` of `charts/xrd-registry`.

`make test` = pytest (fast, no cluster). `make render XRD=bucket` =
`function-pythonic render` on examples. `make e2e XRD=bucket` = apply examples on
kind, wait Ready, assert on the emulator via boto3 (e.g. bucket policy contains
deny-insecure-transport, public access block on), try a forbidden XR and assert
rejection, delete and assert cleanup.

### Skills

- **new-xrd**: input "a <thing> XRD for <cloud>". Search the Terraform registry API
  (`registry.terraform.io/v1/modules/search?q=<thing>&provider=<cloud>`), present
  top candidates (downloads, verified, version), ask the user to pick. Pull the
  module's `variables.tf`, map each variable → MR field(s), ask the user which
  should be locked/forbidden, write `reference.yaml`, XRD, Python, tests, examples,
  four docs, chart toggle. Finish by running `make test render e2e` for that XRD.
- **add-cloud**: input "add <cloud> to <XRD>". Ask for (or search and offer) a
  reference module for that cloud, then the same mapping flow scoped to a new
  `spec.<cloud>` block + `<cloud>.py`; extends the `provider` enum and CEL rule;
  confirms how shared fields (name, tags) map on the new cloud.
- **xrd-test**: run and interpret the test layers; points at TROUBLESHOOTING.md.

AGENTS.md documents conventions (layout, naming, guardrail rules, kube-context rule,
the four docs and what each must contain) so any agent, not just Claude skills,
follows them.

### Docs per XRD

- README.md: what it is, minimal example, architecture (resources composed), guardrails.
- USAGE.md: full field reference (generated from `reference.yaml`), examples
  minimal → full, dependency usage, status fields.
- IAM.md: provider permissions needed per cloud, function permissions for data sources.
- TROUBLESHOOTING.md: common failure states, how to read conditions/events, emulator caveats.

## Calls I made (check these)

- API group `platform.zcentric.com`, version `v1alpha1` (user decision).
- Registry is installed via a Helm chart (not a Crossplane Configuration package).
- Data sources use boto3 inside the function, not observe-only MRs.
- Database is in v1 scope to prove the dependency pattern.
- Tags/labels as a shared field alongside `name`.
- Build order: AGENTS.md + skills first, then the three v1 XRDs are built *through*
  the skills (proves them). Proposed guardrails for each XRD are shown to the user
  for approval before being written.
- VpcLookup matching: filters = tags (e.g. `Name`) and/or `vpcId`; exactly one VPC
  must match — zero or several → not Ready, `status.message` explains, never picks
  one. Subnets: all subnets in the VPC, optionally narrowed by a tag filter
  (e.g. `tier=private`); published as `status.subnetIds` with AZs.

## Open / left to the builder

- Exact MR field mapping per module variable (done by the skill per XRD).
- Whether a variable that has no Crossplane MR equivalent is dropped or emulated —
  decide per variable; must be listed in `reference.yaml` either way.
