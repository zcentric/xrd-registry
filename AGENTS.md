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
| Team XRD composing registry XRDs ("bucket that sends creation events to a queue") | `.claude/skills/custom-xrd` |

## Bootstrap rule

The shared tooling is built on first use, not up front. Before building the first
XRD, check these exist; if any is missing, build it per the plan task named, then
continue:

| Missing | Build per plan |
|---------|----------------|
| `Makefile`, `hack/` (aws-emulator + Crossplane + providers on OrbStack k8s) | Task 1 |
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
  iam/provider-policy.json       # provider IAM, scoped by the managed-by tag (resource XRDs)
python/registry/
  core/                          # shared: base.py guardrails.py (Guardrail engine) deletion.py naming.py tags.py datasource.py
  xrds/<name>/__init__.py        # class <Kind>(RegistryComposite)
  xrds/<name>/<cloud>.py         # aws.py, gcp.py … one per cloud
tests/
  core/  xrds/test_<name>*.py  e2e/test_<name>.py
xrds/guardrail/                  # the cluster-scoped Guardrail XRD (platform-owned policy)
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
| `tags` | `map[string]string`. Org tags `managed-by=crossplane`, `xr-namespace`, `xr-name` are added by the base class; consumers setting those keys are **rejected** (CEL + base class). Cloud code puts `self.tags` on every taggable resource. |
| `deletionPolicy` | `Delete \| Retain \| Force`. **No schema default** — unset means the Guardrail default, else `Retain`. Absent on data-source XRDs. |

Per-cloud fields: TF variable `snake_case` → `camelCase`; keep the module's types and
nesting. **Every** module input that maps to a provider field is in the
schema — the platform team restricts them at runtime with `Guardrail`s, not by
leaving them out. Generate the cloud block with `hack/tfschema.py` (usage in its header).

Module defaults are **never** schema defaults (a schema default makes every field "set",
so Guardrail `defaults` could never apply). They live in `<cloud>.py` as
`MODULE_DEFAULTS` (generate with `hack/tfschema.py … defaults`), applied under the
effective spec: `{**MODULE_DEFAULTS, **c.cloud_spec}`. The schema description names the
module default.

Mirror the module's own logic for which resources exist and how inputs are normalised
(e.g. `"true"`/`Enabled` statuses, filter shapes): users bring module knowledge with them.

A cloud whose reference is one module per product (GCP Memorystore) gets one sub-block per
product (`spec.gcp.{redis, redisCluster, …}`); reference.yaml variables then carry
`submodule:` and `field: <block>.<field>`, and `hack/tfschema.py … gcp:<submodule>` generates
one sub-block.

### Common fields (multi-cloud XRDs)

A concept that means the same on every cloud (engine, version, replicas, TLS, maintenance
window, network) is a **root field** under `spec`, next to `name`/`provider`. Each cloud keeps
its own field for it too. The XRD's `common.py` maps root → cloud
(`entries(effective) -> [(cloud_path, value, root_field)]`, set as `COMMON` on the class);
`core/common.py` applies it before cloud code runs:

- **A cloud field the consumer set wins** over the mapped root value (the escape hatch for
  values the mapping doesn't know yet, e.g. a new GCP version). Unset both → module default.
- Mapping is a rule plus a short exceptions table (`"7.2"` → `REDIS_7_2`, `"6.x"` → `REDIS_6_X`),
  so new values that follow the pattern need no release.
- A Guardrail lock on a root field binds the cloud fields it maps to, and a lock on a cloud
  field binds the root value the consumer set: a contradiction is a `GuardrailViolation`
  naming both paths.
- A root value a product can't honour raises `ValueError` (InvalidSpec) naming the field.
- Common outputs go in `status.endpoint` / `status.readerEndpoint`; `status.<cloud>` keeps the
  module outputs.

Example: Cache (`python/registry/xrds/cache/common.py`); design in
`docs/superpowers/specs/2026-12-12-cache-common-fields-design.md`.

`spec.encryptionKey.<cloud>` (Bucket, Cache, Queue, Topic, Database) is the customer-managed key root field: one key per cloud, which the
platform locks in a Guardrail. `core/keys.key_for` validates its shape and that its region matches the resource
(keys are regional); each XRD's `common.py` maps it to the cloud's key fields.

### Connection Secret

Every resource XRD gives apps one Secret, `<kind>-<metadata.name>` (overridable with
`spec.writeConnectionSecretToRef.name`), via `self.publish_connection(values, required=…)`.
Keys are `<KIND>_<THING>` in upper case, the same on every cloud (`CACHE_HOST`, `BUCKET_NAME`),
so charts use `envFrom`. It is written once the `required` keys are known, keeps a key's last
value when the provider briefly stops reporting it, and holds credentials only when the service
uses them (a cache AUTH token, copied with `self.secret_value(name, key)`; never cloud keys: apps
use their own role). Secrets never go in status.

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
from . import aws

class Bucket(RegistryComposite):
    CLOUDS = {'aws': aws}                 # aws.compose(self) renders resources
    OWNS_RESOURCES = True                 # False for data sources
```

`RegistryComposite.compose()` order — do not reimplement any of it in an XRD:
1. validate shared spec;
2. fetch every `Guardrail` targeting this kind (required resources) and evaluate it
   against the XR (see Guardrails). Any violation → fatal result, **nothing else runs**
   (Crossplane keeps existing resources untouched on a fatal result);
3. build the effective spec: guardrail `defaults` ← consumer spec ← `locked`;
   then, if the class sets `COMMON`, map root fields into the cloud block (see Common fields);
4. `CLOUDS[spec.provider].compose(self)` — cloud code reads only the effective spec
   (`self.cloud_spec`);
5. on every desired resource: `managementPolicies` from `deletionPolicy`, merged tags;
6. set `status.guardrails`, `status.message`, readiness.

Helpers cloud modules use: `self.xr_name`, `self.effective` (whole effective spec, plain
dict), `self.cloud_spec` (`effective[provider]`), `self.deletion_policy`, `self.tags`;
`self.setting(key)` (registry settings ConfigMap `xrd-registry-settings` from chart values,
e.g. `awsAccountId`, `awsPartition`, `gcpProject`; None when unset); `self.observed_status` (the XR's
current status, plain dict); `self.requirements_pending` (True on the pass where
function-pythonic is still fetching required resources: data sources skip cloud calls then);
`self.require(kind, name)` (see Data sources and dependencies). `self.publish_connection(values, required)` and
`self.secret_value(name, key)` (see Connection Secret). The base class sets
`managementPolicies` and `providerConfigRef` on every `*.m.upbound.io` resource.

Cloud code rejects spec combinations the schema can't express by raising `ValueError`;
the base turns it into a fatal `InvalidSpec` result naming the field. Sub-resources take
the parent's id as an observed wrapper (`bucket.status.atProvider.id`): until it is known
function-pythonic leaves them out, so they are created after the parent exists.

`registry/core/compat.py` patches function-pythonic v0.7.1 so a required resource with
zero matches (e.g. no Guardrails yet) counts as supplied; without it every reconcile after
the first stops before composing. Keep it until upstream fixes `get_requireds`.

function-pythonic facts: `self.requireds.<name>(kind, apiVersion, name=…)` or
`labels={}` (empty = every object of that kind); a plain dict converts with
`registry.core.base.plain(wrapper)`; plain dicts can be assigned into resources.

## Guardrails

Guardrails are **data the platform team deploys**, not code. `Guardrail` is a
cluster-scoped XRD in this registry (`xrds/guardrail/`); nothing XRD-specific lives in
Python. The registry ships suggested baselines as examples
(`xrds/<name>/examples/guardrail-baseline.yaml`), never installed by default.

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Guardrail                        # scope: Cluster
metadata: { name: bucket-baseline }
spec:
  target: { kind: Bucket }
  namespaceSelector: { matchLabels: { env: prod } }   # optional; omitted = all namespaces
  locked:                              # consumer must leave unset or set the same value
    aws:
      objectOwnership: BucketOwnerEnforced
      blockPublicAcls: true
      attachDenyInsecureTransportPolicy: true
  defaults:                            # applied when the consumer leaves the field unset
    aws: { versioning: { enabled: "true" } }
  forbidden:                           # dotted spec path → values never allowed
    aws.acl: [public-read, public-read-write]
  deletionPolicy: { allowed: [Retain, Delete], default: Retain }
  exceptions:
  - name: public-website-assets        # shown in XR status for audit
    match:
      name: '^company-.*-site$'        # regex, fullmatch against spec.name
      namespaces: [web]                # optional
    ignore: [aws.blockPublicAcls, aws.acl]   # keys from locked / forbidden, or deletionPolicy
    reason: "Approved public website bucket, SEC-123"
```

Rules:
- Paths are the **consumer's** field paths (`aws.blockPublicAcls`), never MR paths.
  Because every module input is in the schema, anything the module can do can be
  locked — e.g. HTTPS-only is `locked: aws.attachDenyInsecureTransportPolicy: true`.
- **Always reject, never silently override.** Consumer sets a locked field to a
  different value, uses a forbidden value, or a `deletionPolicy` not in `allowed` →
  fatal result `GuardrailViolation`, XR `Synced=False`, message names the field, the
  required value and the Guardrail. Same value as the lock → fine.
- Locked fields the consumer left unset are filled in with the locked value.
- `exceptions`: when `match` fits (regex `fullmatch` on `spec.name`, and namespace if
  given), the listed keys are not enforced for that XR; a locked key then behaves as
  a default. Exceptions used are listed in `status.guardrails.exceptions`.
- Several Guardrails can match one XR; all apply. Two locks on the same path with
  different values → `GuardrailConflict`, XR not synced.
- The `Guardrail` XR validates itself (paths exist in the target XRD schema, regexes
  compile, `ignore` keys exist in `locked`/`forbidden`) and reports problems in its
  own status; an invalid Guardrail is not applied and every targeted XR reports
  `GuardrailInvalid` (fail closed).
- Rejection happens in the function (Crossplane reconcile), not at admission:
  `kubectl apply` / `helm install` succeed and the XR reports the violation.
- Org tags (`managed-by`, `xr-namespace`, `xr-name`) are fixed in code for every XRD.
- XRs fetch **every** Guardrail (empty label selector) and filter by `target.kind`, so a
  Guardrail needs no labels to take effect.
- Every guardrail behaviour above has a render test in `tests/core/` using a
  fixture XRD; per-XRD tests only cover XRD-specific merging (e.g. user bucket policy
  merged with the module's deny-insecure statement).

## Data sources and dependencies

- A data-source XRD (`OWNS_RESOURCES = False`, kind ends in `Lookup`) composes **no**
  resources. It queries the cloud SDK from the function (boto3 for AWS, google-auth + REST for GCP;
  shared loop in `networklookup/poll.py`), rate-limits
  with `status.lastChecked` (default 300s), and publishes results in `status`.
- When rate-limited, it re-publishes **every** status field unchanged.
- Lookups must match exactly one object; zero or many → not ready, `status.message`
  says how many matched. Never pick one.
- Consumers reference a data source by name in the same namespace
  (`spec.<thing>Ref.name` when the concept is common, e.g. Cache `networkRef`) and read it with `self.require(kind, name)`: it returns
  the dependency's `status` when it is Ready, else None. On None the cloud code just returns.
- **Never drop observed resources because a dependency is missing.** The base handles
  this: when any `require` returned None it discards the desired resources, calls
  `self.keep_observed()` (re-desires every observed resource unchanged), keeps the XR's
  last status and sets `status.message` to `Waiting for <Kind> <name>: <reason>`, not ready.
  Returning fewer desired resources would make Crossplane delete them.
- First creation with the dependency not ready: the same path composes nothing.
- Example: `NetworkLookup` (data source) and `Cache` (`networkRef`).
- `KeyLookup` (customer-managed key) is consumed through `spec.encryptionKeyRef`, which the base resolves
  for every XRD before the root-field mapping (`core/keys.resolve_ref`); design in
  `docs/superpowers/specs/2026-12-12-encryption-keys-design.md`.

### Function cloud access

Data sources call the cloud from the function pod. The chart installs boto3, google-auth and
requests at function start (`function.pipInstall`, needs PyPI egress) and gives the pod credentials via
`function.serviceAccountAnnotations` (IRSA). Locally `hack/values-local.yaml` points the
function at aws-emulator (`AWS_ENDPOINT_URL`, CA bundle, socat sidecar, hostAliases).
Unit-test lookups with botocore `Stubber` patched into the module's `_client` (see
`tests/xrds/test_networklookup_render.py`), never against a network.

A resource XRD's function changes the cloud itself only where no provider can (Cache applies
ElastiCache service updates: `cache/maintenance.py`). Its permissions ship as
`iam/function-policy.json`, scoped by `managed-by` like the provider policy.

## Provider IAM

Every resource-owning XRD ships `iam/provider-policy.json`: the AWS permissions its providers
need, **scoped by the org tag `managed-by=crossplane`**. The base class puts that tag on every
desired resource, and consumers can't set it. The rules:

- create only with the tag in the request (`aws:RequestTag/managed-by`);
- modify, delete and retag only resources that carry it (`aws:ResourceTag/managed-by`);
- Deny statements: the tag can't be removed (`aws:TagKeys`), changed to another value, or
  added to a resource tagged `managed-by=<other>`;
- reads (`Describe*`/`Get*`/`List*`) and *using* an existing resource without changing it
  (a VPC, default parameter group, prefix list) may be unscoped. Every unscoped Allow that
  changes AWS is listed with its reason in `UNSCOPED` in `tests/test_xrd_consistency.py`,
  and in IAM.md.

Service-specific facts:

- S3 general-purpose buckets evaluate tag conditions only with ABAC on, so Bucket composes a
  `BucketAbac` and makes every other setting wait for it.
- EC2 tag-on-create is scoped with `ec2:CreateAction`.
- ElastiCache, Logs and S3 have no such key, so a compromised provider could claim
  *untagged* resources. IAM.md says so, and suggests an SCP.
- A resource type that cannot be tagged (ElastiCache global datastores) gets its own unscoped
  statement and a note in IAM.md.

Check a policy with `make iam-check`: `hack/iamcheck.py` matches every action, resource
and condition key against AWS's published IAM reference. A condition key an action ignores
silently turns an Allow into a never-allow. aws-emulator does not evaluate IAM, so e2e only
asserts that the tag (and S3 ABAC) is on the created resources.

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
    - { name: block_public_acls, field: blockPublicAcls, status: supported, mrField: BucketPublicAccessBlock.spec.forProvider.blockPublicAcls }
    - { name: create_bucket, status: unsupported, reason: "XR existence controls creation" }
```

`status`: `supported` (in schema) or `unsupported` (absent, with a reason).
Nothing is silently dropped.

## Testing

Three layers, run in order; all must pass before an XRD is done.

| Layer | Command | Needs cluster | Proves |
|-------|---------|---------------|--------|
| unit | `make test` (pytest) | no | helpers, lookup logic (botocore `Stubber`), consistency checks |
| render | `make render XRD=<name>` (pytest via `tests/harness.py`, which runs function-pythonic's `FunctionRunner` like Crossplane does) | no | composed resources for each example; guardrail cases; dependency-missing cases |
| e2e | `make e2e XRD=<name>` | OrbStack k8s + aws-emulator | XR goes Ready; resources exist in the emulator with guardrail config; forbidden XR rejected; deletionPolicy delete behaviour |

Required tests per XRD:
- render: minimal example; full example; the example baseline Guardrail applied
  (locked values reach the MRs; a violating XR is rejected); each `deletionPolicy`
  value; org tags win over user tags.
- schema: `provider: <cloud>` without its block rejected; invalid `name` rejected.
- dependencies (if any): dependency missing on create → nothing composed;
  dependency lost on a live XR → observed resources still desired.
- data sources: zero / many matches; rate-limit skip preserves all status.
- consistency (`tests/test_xrd_consistency.py`, runs for every XRD): reference
  `supported` fields exist in schema, every path in `examples/guardrail-baseline.yaml`
  exists in schema, four docs present and non-empty, composition has no inline Python.

### Cluster rule — never break this

Only OrbStack's local Kubernetes (context `orbstack`) is ever touched. Every command uses
`--context orbstack` (kubectl) or `--kube-context orbstack` (helm) — in scripts use `k`/`h`
from `hack/lib.sh`, whose guard refuses to run unless `orbstack` points at OrbStack's local
API. Other contexts that merely contain "orbstack" (e.g. `rush-orbstack`) are not it.
The cluster is shared with other local work: install only into `crossplane-system` and
`aws-emulator`, and `make down` removes only what `make up install` added — never reset
or delete the OrbStack cluster.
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
| README.md | what it is, minimal example, resources composed per cloud, the suggested baseline Guardrail in plain words, dependencies |
| USAGE.md | full field reference (from `reference.yaml`), examples minimal → full, Helm usage, deletionPolicy incl. how to delete a `Retain` resource, status fields |
| IAM.md | per cloud: each statement of `iam/provider-policy.json`, what it allows and what scopes it, unscopable grants and why, function permissions for lookups |
| TROUBLESHOOTING.md | failure states and their messages, how to read XR/MR conditions with `kubectl --context orbstack`, emulator gaps |

## Definition of done (per XRD)

- [ ] reference.yaml lists every module input
- [ ] `examples/guardrail-baseline.yaml` written (suggestion for the platform team)
- [ ] `make test`, `make render XRD=<name>`, `make e2e XRD=<name>` green
- [ ] four docs written; examples apply cleanly
- [ ] `iam/provider-policy.json` scoped by `managed-by` (resource XRDs); `make iam-check` clean
- [ ] `charts/xrd-registry/values.yaml` has `xrds.<name>.enabled`
- [ ] root `README.md` index lists the XRD
