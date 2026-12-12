# AGENTS.md — XRD Registry

How every XRD in this repo is designed, built, tested and documented. Read this
before touching anything under `xrds/` or `python/registry/`.

Background and decisions: `docs/superpowers/specs/2026-12-11-xrd-registry-design.md`.
Step-by-step bootstrap of the shared tooling: `docs/superpowers/plans/2026-12-11-xrd-registry.md`.

## What this repo is

A registry of Crossplane v2 XRDs owned by a platform team. App teams put a short XR
in their Helm chart; the composition builds the full, policy-compliant set of cloud
resources. Platform policy (guardrails) is baked in and cannot be turned off by
consumers.

## Skills — use them

| Task | Skill |
|------|-------|
| New XRD ("make an S3 bucket XRD") | `.claude/skills/new-xrd` |
| Add a cloud to an existing XRD ("add GCP to Bucket") | `.claude/skills/add-cloud` |
| Run / debug tests for an XRD | `.claude/skills/xrd-test` |

## Bootstrap rule

The shared tooling is built on first use, not up front. Before building the first
XRD, check these exist; if any is missing, build it per the plan task named, then
continue:

| Missing | Build per plan |
|---------|----------------|
| `Makefile`, `hack/` (kind + aws-emulator + Crossplane + providers) | Task 1 |
| `python/registry/core/` | Task 2 |
| `charts/xrd-registry/` | Task 3 |

## Layout

```
xrds/<name>/                     # <name> = lowercase kind, e.g. bucket, vpclookup
  definition.yaml                # the XRD
  composition.yaml               # one pythonic step → class path
  reference.yaml                 # reference TF module(s) + variable mapping
  examples/minimal.yaml          # smallest valid XR
  examples/full.yaml             # exercises most fields
  README.md IAM.md USAGE.md TROUBLESHOOTING.md
python/registry/
  core/                          # shared: base.py guardrails.py deletion.py naming.py tags.py datasource.py
  xrds/<name>/__init__.py        # class <Kind>(RegistryComposite)
  xrds/<name>/<cloud>.py         # aws.py, gcp.py … one per cloud
  xrds/<name>/guardrails.py      # platform-owned policy for this XRD
tests/
  core/  xrds/test_<name>*.py  e2e/test_<name>.py
xrds/_template/                  # copy this to start a new XRD
charts/xrd-registry/             # ships XRDs, Compositions, Function, Python ConfigMaps
hack/                            # local env scripts
```

## Fixed decisions

- API group `platform.zcentric.com`, version `v1alpha1`.
- XRDs: `apiextensions.crossplane.io/v2`, `scope: Namespaced`, no claims.
- Composition engine: function-pythonic v0.7.1
  (`xpkg.crossplane.io/crossplane-contrib/function-pythonic:v0.7.1`), Function name
  `function-pythonic`.
- AWS resources: Upbound provider-aws v2 **namespaced** MRs (`*.aws.m.upbound.io`).
  One `ClusterProviderConfig` named `default`; XRs never pick a ProviderConfig or account.
  Crossplane works in the AWS account it runs in.
- Terraform modules are a **schema reference only**. Nothing ever runs Terraform.

## The XR shape

One XRD per concept, cross-cloud. Shared fields sit directly under `spec`; each
cloud gets its own block.

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Bucket
metadata: { name: assets, namespace: team-a }
spec:
  name: team-a-assets       # shared, required, immutable
  provider: aws             # shared, required, immutable, enum of implemented clouds
  tags: { team: a }         # shared; AWS tags / GCP labels
  deletionPolicy: Retain    # shared; resource-owning XRDs only
  aws: { region: us-east-1, ... }   # every supported variable of the reference module
```

Shared field rules (all in `xrds/_template/definition.yaml` already):

| Field | Rule |
|-------|------|
| `name` | `^[a-z0-9]([a-z0-9-]{1,61}[a-z0-9])$`, immutable. Names every composed resource (suffix with `-<role>` when one XR makes several of a kind). |
| `provider` | enum, immutable. CEL: `self.provider != '<cloud>' \|\| has(self.<cloud>)` per cloud. |
| `tags` | `map[string]string`. Org tags `managed-by=crossplane`, `xr-namespace`, `xr-name` are added by the base class and **win** over user tags. |
| `deletionPolicy` | `Delete \| Retain \| Force`, default `Retain`. Absent on data-source XRDs. |

Per-cloud fields: TF variable `snake_case` → `camelCase`; keep the module's types,
nesting and defaults unless a guardrail overrides them.

### deletionPolicy

| Value | While it lives | On XR delete |
|-------|----------------|--------------|
| `Delete` | cloud deletion protection off | deleted; fails safely if the cloud refuses (non-empty bucket); RDS takes a final snapshot |
| `Retain` | deletion protection **on** where the service has it | MR `managementPolicies: [Observe, Create, Update, LateInitialize]` → orphaned, not deleted |
| `Force` | deletion protection off | deleted, obstacles bypassed (S3 `forceDestroy`, RDS `skipFinalSnapshot`) |

Crossplane runs no composition code at delete time. To delete a `Retain` resource:
change to `Delete`/`Force`, wait for reconcile, then delete (Helm: upgrade, then
uninstall). Every resource-owning XRD's USAGE.md says this.

## Composition pattern

Every `composition.yaml` is one step and contains **no Python**:

```yaml
pipeline:
- step: compose
  functionRef: { name: function-pythonic }
  input:
    apiVersion: pythonic.fn.crossplane.io/v1alpha1
    kind: Composite
    composite: registry.xrds.<name>.<Kind>
```

The class subclasses `registry.core.base.RegistryComposite`:

```python
from registry.core.base import RegistryComposite
from . import aws, guardrails

class Bucket(RegistryComposite):
    CLOUDS = {'aws': aws}                 # aws.compose(self) renders resources
    GUARDRAILS = guardrails.GUARDRAILS    # {'aws': [Locked(...), Forbidden(...)]}
    OWNS_RESOURCES = True                 # False for data sources
```

`RegistryComposite.compose()` order — do not reimplement any of it in an XRD:
1. validate shared spec;
2. `CLOUDS[spec.provider].compose(self)`;
3. on every desired resource: `managementPolicies` from `deletionPolicy`, merged tags;
4. apply `GUARDRAILS[spec.provider]` (**after** cloud code, so cloud code cannot bypass them);
5. set `status.message`, readiness.

Helpers cloud modules use: `self.xr_name`, `self.cloud_spec`, `self.deletion_policy`,
`self.tags`, `self.require(kind, api_version, name, ready_fields)`, `self.keep_observed()`.

## Guardrails

Platform-owned. Only the platform team edits `guardrails.py`; never weaken one to
make a test pass.

| Kind | In the XRD schema | At runtime | Example |
|------|-------------------|------------|---------|
| `Locked(kind, path, value)` | field **absent** | value forced on every desired resource of `kind` | S3 public-access-block flags `true`; deny non-HTTPS bucket policy |
| `Forbidden(spec_path, values, message)` | CEL rule rejecting the values | fatal result, XR not ready | `aws.acl` in `public-read`, `public-read-write` |
| Org-wide | — | base class, every XRD | org tags |

When a locked thing must merge with user input (e.g. a user bucket policy), the
guardrail merges and its statement always survives. Every guardrail has a test that
tries to defeat it.

## Data sources and dependencies

- A data-source XRD (`OWNS_RESOURCES = False`, kind ends in `Lookup`) composes **no**
  resources. It queries the cloud SDK from the function (boto3 for AWS), rate-limits
  with `status.lastChecked` (default 300s), and publishes results in `status`.
- When rate-limited, it re-publishes **every** status field unchanged.
- Lookups must match exactly one object; zero or many → not ready, `status.message`
  says how many matched. Never pick one.
- Consumers reference a data source by name in the same namespace
  (`spec.<cloud>.<thing>Ref.name`) and read it with `self.require(...)`.
- **Never drop observed resources because a dependency is missing.** If the
  dependency is gone or not ready and the XR already has composed resources, call
  `self.keep_observed()` and use last-known values copied into the consumer's own
  status. Returning fewer desired resources makes Crossplane delete them.
- First creation with the dependency not ready: compose nothing, not ready, message
  names the dependency.

## reference.yaml

Records what each cloud block models. Every input of the reference module appears
exactly once:

```yaml
clouds:
  aws:
    module: terraform-aws-modules/s3-bucket/aws
    version: 5.18.0
    variables:
    - { name: versioning, field: versioning, status: supported, mrField: BucketVersioning.spec.forProvider.versioningConfiguration }
    - { name: block_public_acls, status: locked, reason: "guardrail: never public" }
    - { name: create_bucket, status: unsupported, reason: "XR existence controls creation" }
```

`status`: `supported` (in schema), `locked` (absent from schema, set by a
guardrail), `unsupported` (absent, with a reason). Nothing is silently dropped.

## Testing

Three layers, run in order; all must pass before an XRD is done.

| Layer | Command | Needs cluster | Proves |
|-------|---------|---------------|--------|
| unit | `make test` (pytest) | no | helpers, lookup logic (botocore `Stubber`), consistency checks |
| render | `make render XRD=<name>` (`function-pythonic render`) | no | composed resources for each example; guardrail defeat tests; dependency-missing cases |
| e2e | `make e2e XRD=<name>` | kind + aws-emulator | XR goes Ready; resources exist in the emulator with guardrail config; forbidden XR rejected; deletionPolicy delete behaviour |

Required tests per XRD:
- render: minimal example; full example; each guardrail defeated-attempt; each
  `deletionPolicy` value; org tags win over user tags.
- schema: `provider: <cloud>` without its block rejected; invalid `name` rejected;
  forbidden values rejected.
- dependencies (if any): dependency missing on create → nothing composed;
  dependency lost on a live XR → observed resources still desired.
- data sources: zero / many matches; rate-limit skip preserves all status.
- consistency (`tests/test_xrd_consistency.py`, runs for every XRD): reference
  `supported` fields exist in schema, `locked` fields absent, each `Forbidden` has a
  CEL rule, four docs present and non-empty, composition has no inline Python.

### Cluster rule — never break this

Only the local kind cluster `xrd-registry` is ever touched. Every command uses
`--context kind-xrd-registry` (kubectl), `--kube-context kind-xrd-registry` (helm)
or `--name xrd-registry` (kind) — in scripts use `k`/`h` from `hack/lib.sh`.
Never rely on the current context; it may be a real cluster. `make check-context`
fails on violations.

### aws-emulator

Local AWS is `aws/aws-emulator` (built from its Dockerfile, in-cluster, port 9297,
HTTPS with its own CA, generated credentials, in-memory state). It does **not**
evaluate IAM or resource policies: e2e asserts the configuration a guardrail
produces (policy document present, flags on), not enforcement. Known gaps live in
each XRD's TROUBLESHOOTING.md.

## Docs per XRD

| File | Must contain |
|------|--------------|
| README.md | what it is, minimal example, resources composed per cloud, guardrails in plain words, dependencies |
| USAGE.md | full field reference (from `reference.yaml`), examples minimal → full, Helm usage, deletionPolicy incl. how to delete a `Retain` resource, status fields |
| IAM.md | per cloud: provider permissions (actions on which resources), function permissions for lookups |
| TROUBLESHOOTING.md | failure states and their messages, how to read XR/MR conditions with `kubectl --context kind-xrd-registry`, emulator gaps |

## Definition of done (per XRD)

- [ ] reference.yaml lists every module input
- [ ] guardrails approved by the user
- [ ] `make test`, `make render XRD=<name>`, `make e2e XRD=<name>` green
- [ ] four docs written; examples apply cleanly
- [ ] `charts/xrd-registry/values.yaml` has `xrds.<name>.enabled`
- [ ] root `README.md` index lists the XRD
