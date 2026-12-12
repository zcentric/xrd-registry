# XRD Registry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Crossplane v2 XRD registry (Bucket, VpcLookup, Database on AWS) composed by function-pythonic with a shared Python package, platform guardrails, docs, and Claude skills for adding XRDs/clouds, all testable on kind + aws-emulator.

**Architecture:** XRDs are YAML (`xrds/<name>/`); every Composition is one function-pythonic step that names a class in the shared `registry` Python package (`python/registry/`). `RegistryComposite` handles common spec, provider dispatch, deletion policy, org tags and a post-render guardrail pass. A Helm chart ships XRDs, Compositions, the Function and the Python package (as ConfigMaps). `hack/` builds a kind cluster with aws-emulator, Crossplane v2 and provider-aws.

**Tech Stack:** Crossplane v2, function-pythonic v0.7.1, Upbound provider-aws (s3, ec2, rds; namespaced `*.aws.m.upbound.io`), Python 3.12, pytest, boto3 (+ botocore Stubber), PyYAML, Helm 3, kind, aws/aws-emulator.

**Status (2026-12-11):** Re-scoped by the user — only AGENTS.md, CLAUDE.md, the skills and `xrds/_template/` were built (part of Task 4). Tasks 1–3 are the bootstrap the `new-xrd` skill runs on first use; Tasks 5–8 happen when XRDs are requested.

**Spec:** `docs/superpowers/specs/2026-12-11-xrd-registry-design.md`

## Global Constraints

- API group `platform.zcentric.com`, version `v1alpha1`.
- XRDs: `apiextensions.crossplane.io/v2`, `scope: Namespaced`, no claims.
- Function: `xpkg.crossplane.io/crossplane-contrib/function-pythonic:v0.7.1`, Function object name `function-pythonic`; step input `apiVersion: pythonic.fn.crossplane.io/v1alpha1`, `kind: Composite`, `composite: <dotted class path>`.
- MRs: namespaced Upbound provider-aws v2 (`*.aws.m.upbound.io`), one `ClusterProviderConfig` named `default`; XRs never choose a ProviderConfig.
- Every `kubectl`/`helm`/`kind` call in `Makefile` and `hack/` uses context `kind-xrd-registry` explicitly (`--context` / `--kube-context` / `--name xrd-registry`). Never current-context.
- Shared spec fields: `spec.name`, `spec.provider` (enum, required), `spec.tags` (map[string]string), `spec.deletionPolicy` (`Delete|Retain|Force`, default `Retain`; resource-owning XRDs only).
- Org tags on every AWS resource: `managed-by=crossplane`, `xr-namespace=<ns>`, `xr-name=<metadata.name>`; consumers cannot override them.
- Module variables: TF snake_case → camelCase; every reference-module variable is `supported`, `locked` or `unsupported` (with reason) in `reference.yaml`.
- Docs per XRD: README.md, IAM.md, USAGE.md, TROUBLESHOOTING.md.
- Python is never inlined in Compositions.

## Review Focus

1. **Dependency disappears on a live XR** (VpcLookup deleted/not ready while a Database exists): the function must keep emitting the already-observed composed resources using last-known values from XR status, never drop them (dropping = Crossplane deletes the RDS instance). Test in Task 7.
2. **`provider: aws` with no `aws:` block, or `spec.name` invalid** (uppercase, >63 chars, `_`): rejected at admission with a readable message, not a function error. Tests in Task 2 (schema helper) and Task 5 (render + e2e).
3. **Switching `deletionPolicy` on a live XR** (`Retain` → `Force`): MR `managementPolicies` and AWS deletion-protection fields update on the next reconcile, which is the documented delete path. Test in Task 2 (unit) and Task 7 (e2e).
4. **Consumer tries to get around a lock** (own `policy` allowing HTTP while `attachDenyInsecureTransportPolicy` is locked, `tags.managed-by: me`): deny statement still in the merged policy, org tag wins. Tests in Task 5.
5. **Rate-limited data-source skip**: when VpcLookup skips the AWS call, every status field is preserved byte-for-byte (otherwise dependents see empty IDs). Test in Task 6.

---

### Task 1: Local environment spike (kind + aws-emulator + Crossplane + provider-aws)

Throwaway-quality checks, keeper-quality scripts. **Stop condition:** if provider-aws cannot create an S3 bucket against the emulator from inside the cluster after trying the fallback, stop and report to the user before Task 2.

**Files:**
- Create: `Makefile`, `hack/lib.sh`, `hack/kind.yaml`, `hack/up.sh`, `hack/down.sh`, `hack/emulator/Dockerfile`, `hack/emulator/deploy.yaml`, `hack/emulator/bootstrap.sh`, `hack/crossplane/{providers.yaml,providerconfig.yaml,runtimeconfig.yaml}`, `hack/spike/{bucket.yaml,vpc.yaml,dbinstance.yaml}`, `hack/check-context.sh`, `.gitignore`, `pyproject.toml`
- Create: `docs/spike-results.md`

**Interfaces:**
- Produces: `hack/lib.sh` exporting `KCTX=kind-xrd-registry` and functions `k` (kubectl --context "$KCTX"), `h` (helm --kube-context "$KCTX"); Make targets `tools up down check-context`; Secret `crossplane-system/aws-emulator-creds` (key `credentials`, INI) and ConfigMap `crossplane-system/aws-emulator-ca` (key `ca.pem`); DeploymentRuntimeConfig `aws-emulator` mounting the CA and setting `AWS_CA_BUNDLE`, `SSL_CERT_FILE`; ClusterProviderConfig `default`.
- Produces: `pyproject.toml` dev deps: `crossplane-function-pythonic==0.7.1`, `pytest`, `boto3`, `pyyaml`.

- [ ] **Step 1: Context guard first.** `hack/check-context.sh`: grep `Makefile hack/` for `kubectl `, `helm `, `kind ` invocations not going through `k`/`h` or lacking `--context`/`--kube-context`/`--name`; exit 1 listing offenders. `make check-context` runs it. Run it on a deliberately bad line to see it fail, remove the line, see it pass.
- [ ] **Step 2: `make tools`**: `brew install kind helm crossplane-cli` if missing; `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'`.
- [ ] **Step 3: Emulator image.** `hack/emulator/Dockerfile` per AWS docs (`amazonlinux:2023-minimal`, RPM by `uname -m` → `x86_64|aarch64`, `EMULATOR_BIND_ADDRESS=0.0.0.0`, `EMULATOR_TELEMETRY=off`, `USER 1000`). `up.sh` builds `aws-emulator:local` and `kind load docker-image` into the cluster.
- [ ] **Step 4: `make up`** — `kind create cluster --name xrd-registry --config hack/kind.yaml`; emulator Deployment + Service `aws-emulator.aws-emulator.svc:9297`; `bootstrap.sh` copies `~/.aws/emulator/9297/{emulator_credentials,ca.pem}` out of the pod into the Secret/ConfigMap above; Helm-install Crossplane v2 (latest 2.x) into `crossplane-system`; apply providers (`provider-aws-s3`, `-ec2`, `-rds`, latest v2) using runtimeconfig `aws-emulator`; ClusterProviderConfig `default` with credentials Secret, endpoint `https://aws-emulator.aws-emulator.svc:9297` for s3/ec2/rds/sts, `skip_credentials_validation`, `skip_requesting_account_id`, `skip_metadata_api_check`, `s3_use_path_style: true`. Idempotent (re-run is a no-op).
- [ ] **Step 5: Prove it.** Apply `hack/spike/bucket.yaml` (Bucket + BucketPublicAccessBlock + BucketPolicy), `vpc.yaml` (VPC + 2 Subnets tagged `Name=spike`, `tier=private`), `dbinstance.yaml` (SubnetGroup + Instance with `manageMasterUserPassword: true`). Run `k wait --for=condition=Ready --timeout=5m` on each. Then from a pod with the CA run `aws ec2 describe-vpcs --filters Name=tag:Name,Values=spike` and `aws s3api get-public-access-block`.
- [ ] **Step 6: Fallback if TLS hostname fails** (`x509: certificate is valid for 127.0.0.1`): add a `socat` sidecar to the provider/function pods via DeploymentRuntimeConfig listening on `127.0.0.1:9297` → the Service, and point endpoints at `https://127.0.0.1:9297`. Retry Step 5.
- [ ] **Step 7: Record** in `docs/spike-results.md`: which path worked, every resource/field that failed or was ignored (→ copy into each XRD's TROUBLESHOOTING.md later), the exact ConfigMap label/data layout function-pythonic v0.7.1 expects for `--packages-configmaps` (read its README), and whether `self.requireds` can fetch a namespaced XR. Delete spike resources; `make down` then `make up` succeeds from scratch.
- [ ] **Step 8: Commit** — `git commit -m "feat: local kind + aws-emulator + crossplane environment"`

### Task 2: Core Python package

**Files:**
- Create: `python/registry/__init__.py`, `python/registry/core/{__init__.py,naming.py,tags.py,guardrails.py,deletion.py,base.py}`, `python/registry/xrds/__init__.py`
- Create: `tests/core/{test_naming.py,test_tags.py,test_guardrails.py,test_deletion.py,test_base_render.py}`, `tests/fixtures/echo/{xr.yaml,composition.yaml}`, `python/registry/xrds/_echo/{__init__.py,aws.py}` (test-only XRD, excluded from chart), `tests/conftest.py`

**Interfaces:**
- Produces:
  - `naming.NAME_PATTERN = r'^[a-z0-9]([a-z0-9-]{1,61}[a-z0-9])$'`; `naming.resource_name(base: str, suffix: str = '') -> str` (joins with `-`, ≤63 chars, raises `ValueError` otherwise).
  - `tags.org_tags(namespace: str, name: str) -> dict[str, str]`; `tags.merge(user: dict, org: dict) -> dict` (org wins).
  - `guardrails.evaluate(spec: dict, name: str, namespace: str, ns_labels: dict, target_kind: str, guardrails: list[dict]) -> Evaluation` — pure, dicts in/out. `Evaluation` dataclass: `effective: dict` (defaults ← spec ← locked), `violations: list[str]`, `conflicts: list[str]`, `invalid: list[str]`, `applied: list[str]` (Guardrail names), `exceptions: list[str]` (exception names used). Contract: AGENTS.md "Guardrails" (reject, exceptions regex `fullmatch` on `spec.name`, fail closed).
  - `guardrails.validate(guardrail: dict, target_schema: dict | None) -> list[str]` — problems with a Guardrail (unknown paths, bad regex, ignore keys not in locked/forbidden, unknown target).
  - `deletion.management_policies(policy: str) -> list[str]` — `Retain` → `['Observe','Create','Update','LateInitialize']`, `Delete`/`Force` → `['*']`; raises `ValueError` on anything else.
  - `base.RegistryComposite(BaseComposite)`: class attrs `CLOUDS: dict[str, module]` (e.g. `{'aws': aws}`), `OWNS_RESOURCES: bool = True`. `compose()` order per AGENTS.md "Composition pattern": validate → require all `Guardrail` XRs + the XR's `Namespace` → `evaluate` → on violations/conflicts/invalid `results.fatal(...)` and return → `self.cloud.compose(self)` → `managementPolicies` + org tags → `status.guardrails`, `status.message`.
  - `registry.xrds.guardrail.Guardrail` (cluster-scoped XRD `guardrails.platform.zcentric.com`, files `xrds/guardrail/**`): requires all `CompositeResourceDefinition`s, finds the target by `spec.names.kind`, publishes `status.valid: bool`, `status.problems: [str]` from `validate`. Helpers for cloud modules: `self.xr_name`, `self.cloud_spec` (= `spec.<provider>`), `self.deletion_policy`, `self.tags` (merged).
  - `tests/conftest.py`: fixture `render(xr: str|dict, composition: str, observed: list[dict] = [], required: list[dict] = []) -> dict` returning `{'xr': {...}, 'resources': {name: dict}, 'results': [...]}` by shelling out to `function-pythonic render --python-path python` with temp files.

- [ ] **Step 1: Failing unit tests** for naming/tags/deletion/guardrails — guardrail cases: lock filled when unset; same value OK; different value → violation naming field, value, Guardrail; forbidden value; deletionPolicy not allowed; defaults; namespaceSelector; exception regex fullmatch (partial match must NOT exempt); exception namespace filter; two Guardrails conflicting; invalid Guardrail → every target XR gets `invalid` (fail closed). E.g.:

```python
def test_resource_name_too_long():
    with pytest.raises(ValueError): resource_name('a'*60, 'policy')
def test_org_tags_win():
    assert merge({'managed-by': 'me', 'team': 'a'}, org_tags('ns', 'x'))['managed-by'] == 'crossplane'
def test_retain_has_no_delete():
    assert 'Delete' not in management_policies('Retain') and management_policies('Force') == ['*']
```
- [ ] **Step 2: Run** `.venv/bin/pytest tests/core -q` → FAIL (import errors).
- [ ] **Step 3: Implement** naming, tags, deletion, guardrails.
- [ ] **Step 4: Render tests** on the `_echo` XRD (composes one `s3.aws.m.upbound.io` Bucket): `test_org_tags_applied`, `test_retain_policy_on_mr`, `test_switch_retain_to_force_updates_mr` (render twice with different `deletionPolicy`, assert `managementPolicies` changes — Review Focus 3), `test_guardrail_violation_is_fatal_and_composes_nothing`, `test_locked_value_reaches_mr`, `test_guardrail_xr_reports_unknown_path`.
- [ ] **Step 5: Implement `base.py`**; all `tests/core` pass.
- [ ] **Step 6: Commit** — `feat: registry core package (naming, tags, guardrails, deletion, base)`

### Task 3: Helm chart + install into kind

**Files:**
- Create: `charts/xrd-registry/{Chart.yaml,values.yaml,templates/function.yaml,templates/xrds.yaml,templates/python-configmaps.yaml,templates/_helpers.tpl}`, `hack/chart-sync.sh`
- Modify: `Makefile` (targets `chart-sync install`), `.gitignore` (`charts/xrd-registry/files/`)
- Test: `tests/chart/test_chart.py`

**Interfaces:**
- Consumes: ConfigMap layout recorded in `docs/spike-results.md` (Task 1).
- Produces: `values.yaml` keys `xrds.<name>.enabled` (bool), `function.runtimeConfig` (name, default `aws-emulator` locally). `chart-sync.sh` copies `python/registry/**/*.py` (excluding `_echo`, `tests`) and `xrds/*/{definition,composition}.yaml` into `charts/xrd-registry/files/`. Function `function-pythonic` with DeploymentRuntimeConfig args `--packages-configmaps`, `--pip-install boto3`. `make install` = chart-sync + `h upgrade --install xrd-registry charts/xrd-registry -n crossplane-system`.

- [ ] **Step 1: Failing test** `test_chart.py`: `helm template` with `xrds.bucket.enabled=false` renders no `buckets.platform.zcentric.com` XRD; default render has one ConfigMap per Python package with the function-pythonic package label; no ConfigMap contains `_echo`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** chart + sync script. **Step 4:** tests pass; `make install` on kind; `k get functions function-pythonic` Healthy.
- [ ] **Step 5: Commit** — `feat: helm chart for registry`

### Task 4: Agent docs, skills, and authoring tools

**Files:**
- Create: `AGENTS.md`, `CLAUDE.md` (contents: `@AGENTS.md`), `README.md` (registry index), `.claude/skills/new-xrd/SKILL.md`, `.claude/skills/add-cloud/SKILL.md`, `.claude/skills/xrd-test/SKILL.md`, `hack/tfmodule.py`, `xrds/_template/{definition.yaml,composition.yaml,reference.yaml,README.md,IAM.md,USAGE.md,TROUBLESHOOTING.md,examples/minimal.yaml}`
- Test: `tests/tools/test_tfmodule.py`, `tests/fixtures/tfregistry/{search.json,module.json}`, `tests/test_xrd_consistency.py`
- Modify: `Makefile` (`test render e2e` targets taking `XRD=`)

**Interfaces:**
- Produces: `hack/tfmodule.py search <query> <provider>` → JSON list `[{id, downloads, verified, version, description}]` sorted by verified then downloads (registry API `https://registry.terraform.io/v1/modules/search?q=&provider=`); `hack/tfmodule.py inputs <ns/name/provider> [version]` → JSON `[{name, camel, type, description, default, required}]` from `/v1/modules/<id>/<version>` `root.inputs`. stdlib only (`urllib`, `json`).
- Produces: `reference.yaml` schema: `clouds.<cloud>.module` (id), `.version`, `.variables` list of `{name, field, status: supported|locked|unsupported, reason?, mrField?}`.
- Produces: `test_xrd_consistency.py`, parametrised over `xrds/*/` except `_template`: (a) every `supported` field exists under `spec.<cloud>` in `definition.yaml`; (b) every `locked` field is absent; (c) every `Forbidden` guardrail has a CEL rule in the XRD mentioning each forbidden value; (d) all four docs exist and are non-empty; (e) `composition.yaml` uses the class path `registry.xrds.<name>.<Kind>` and no inline Python; (f) resource-owning XRDs have `deletionPolicy` with default `Retain`.
- `make render XRD=x` = `function-pythonic render` on each `xrds/x/examples/*.yaml`; `make e2e XRD=x` = `tests/e2e/test_<x>.py` with `-m e2e` (needs `make up install`).

- [ ] **Step 1: Failing tests** for `tfmodule.py` against recorded fixtures (`test_search_sorts_verified_first`, `test_inputs_camelcases`: `attach_deny_insecure_transport_policy` → `attachDenyInsecureTransportPolicy`, `test_inputs_marks_required_when_no_default`).
- [ ] **Step 2: Implement** `tfmodule.py`; tests pass. Live smoke: `hack/tfmodule.py search s3 aws` returns `terraform-aws-modules/s3-bucket/aws` near the top.
- [ ] **Step 3: Write `AGENTS.md`**: layout, naming, the shared fields, guardrail kinds and "guardrails.py is platform-owned", kube-context rule, test layers, the four docs and what each must contain (copy spec "Docs per XRD"), Review Focus 1 rule ("never drop observed resources when a dependency is missing").
- [ ] **Step 4: Write skills.** `new-xrd`: steps = search (`tfmodule.py search`) → AskUserQuestion with top 3-4 candidates → `inputs` → draft `reference.yaml` mapping each variable to an MR field (look up the MR CRD schema with `k explain` on kind) → present proposed `locked`/`Forbidden`/`unsupported` list and get user approval → copy `_template`, write XRD/Python/tests/examples/docs → `make test render e2e XRD=<x>` → chart toggle. `add-cloud`: ask for a reference module for the new cloud (offer search results) → same mapping into `spec.<cloud>` + `<cloud>.py` → extend `provider` enum + CEL `has(self.<cloud>)` rule → confirm name/tags mapping → tests. `xrd-test`: run layers in order (`test` → `render` → `e2e`), how to read XR/MR conditions with `k`, point at the XRD's TROUBLESHOOTING.md.
- [ ] **Step 5: Consistency test** passes on an empty `xrds/` (only `_template`, skipped).
- [ ] **Step 6: Commit** — `feat: agent docs, skills and authoring tools`

### Task 5: Bucket XRD (built with the new-xrd skill)

Run the `new-xrd` skill for "S3 bucket on AWS". **User gate:** module choice — answered: `terraform-aws-modules/s3-bucket/aws` 5.18.0. Guardrails are the platform team's (deployed `Guardrail`s), not a build-time gate.

**Files:**
- Create: `xrds/bucket/**` (from `_template`), `python/registry/xrds/bucket/{__init__.py,aws.py,guardrails.py}`, `tests/xrds/test_bucket_render.py`, `tests/e2e/test_bucket.py`
- Modify: `charts/xrd-registry/values.yaml` (`xrds.bucket.enabled: true`), `README.md` index

**Interfaces:**
- Consumes: `RegistryComposite`, `guardrails.evaluate`, `render` fixture.
- Produces: `registry.xrds.bucket.Bucket`; status `status.aws.arn`, `status.aws.bucketDomainName`, `status.id`.
- Suggested `examples/guardrail-baseline.yaml` (platform team decides; not installed): locked public-access-block inputs `true`, `objectOwnership: BucketOwnerEnforced`, `attachDenyInsecureTransportPolicy`/`attachRequireLatestTlsPolicy: true`; default SSE `AES256`; forbidden public ACLs. Deletion: `Force` → `forceDestroy: true`.

- [ ] **Step 1: Failing render tests**: `test_minimal_composes_bucket`, `test_baseline_guardrail_locks_reach_mrs`, `test_user_policy_merged_with_deny_insecure` (user policy + `attachDenyInsecureTransportPolicy` → one policy doc containing both — Review Focus 4), `test_user_cannot_override_org_tag`, `test_force_sets_force_destroy`, `test_public_acl_rejected_by_baseline`, `test_exception_allows_public_acl_for_matching_name`.
- [ ] **Step 2: Schema tests** (add to `test_bucket_render.py`, validate examples against `definition.yaml` openAPI + CEL via `crossplane beta validate` or kind dry-run): `provider: aws` without `aws:` rejected; `spec.name: My_Bucket` rejected (Review Focus 2).
- [ ] **Step 3: Implement** per skill; `make test render XRD=bucket` green; consistency test green.
- [ ] **Step 4: e2e** `tests/e2e/test_bucket.py`: apply minimal → Ready; boto3 against emulator asserts PAB flags, ownership, policy contains `aws:SecureTransport`; apply public-acl XR → rejected; delete with `Retain` → bucket still exists; new XR with `Force` + one object → delete → bucket gone.
- [ ] **Step 5: Docs** filled (README/IAM/USAGE/TROUBLESHOOTING incl. spike gaps for S3). **Commit** — `feat: Bucket XRD (aws)`

### Task 6: VpcLookup data-source XRD

Run `new-xrd` in data-source mode (no TF module; schema = filters). **User gate:** approve the schema below.

**Files:**
- Create: `python/registry/core/datasource.py`, `xrds/vpclookup/**`, `python/registry/xrds/vpclookup/{__init__.py,aws.py}`, `tests/core/test_datasource.py`, `tests/xrds/test_vpclookup.py`, `tests/e2e/test_vpclookup.py`, `hack/fixtures/seed-vpc.py`

**Interfaces:**
- Produces: `datasource.should_check(last_checked: str|None, now: datetime, interval_s: int = 300) -> bool`; `datasource.preserve_status(composite, fields: list[str]) -> None`.
- Produces: `registry.xrds.vpclookup.VpcLookup` with `OWNS_RESOURCES = False`. Spec: `spec.provider`, `spec.aws.region`, `spec.aws.vpcId?`, `spec.aws.tags?` (map; at least one of vpcId/tags — CEL), `spec.aws.subnetTags?`. Status: `vpcId`, `cidr`, `subnets: [{id, az, cidr}]`, `subnetIds: [str]`, `lastChecked`, `message`, `found: bool`.
- `aws.lookup(region, vpc_id, tags, subnet_tags, client=None) -> dict` (pure, takes a boto3 ec2 client so tests use `botocore.stub.Stubber`). Exactly one VPC must match, else raise `LookupError` with the count in the message.

- [ ] **Step 1: Failing tests**: `test_should_check_interval`, `test_preserve_status_all_fields` (Review Focus 5), `test_lookup_zero_matches_errors`, `test_lookup_two_matches_errors`, `test_lookup_subnet_tag_filter` (Stubber), render test `test_lookup_error_sets_not_ready_and_message`, render test `test_composes_no_resources`.
- [ ] **Step 2: Implement**; unit + render green.
- [ ] **Step 3: e2e**: `seed-vpc.py` creates VPC `Name=e2e-main` + 2 subnets (`tier=private`, `tier=public`) in the emulator; VpcLookup with `tags: {Name: e2e-main}`, `subnetTags: {tier: private}` → `found: true`, 1 subnet. Second lookup with a non-existent tag → not Ready with message.
- [ ] **Step 4: Docs** (IAM.md: function needs `ec2:DescribeVpcs`, `ec2:DescribeSubnets`). **Commit** — `feat: VpcLookup data-source XRD (aws)`

### Task 7: Database XRD (depends on VpcLookup)

Run `new-xrd` for "RDS database on AWS". **User gates:** module (expected `terraform-aws-modules/rds/aws`), guardrails approval.

**Files:**
- Create: `xrds/database/**`, `python/registry/xrds/database/{__init__.py,aws.py,guardrails.py}`, `tests/xrds/test_database_render.py`, `tests/e2e/test_database.py`
- Modify: `python/registry/core/base.py` (dependency helper), `tests/core/test_base_render.py`

**Interfaces:**
- Produces in `base.py`: `self.require(kind: str, api_version: str, name: str, ready_fields: list[str]) -> dict | None` — wraps `self.requireds`; returns the dependency's status when all `ready_fields` are set, else `None`. Also `self.keep_observed() -> None` — re-emits every currently observed composed resource unchanged into desired.
- Produces: `registry.xrds.database.Database`. Spec adds `spec.aws.network.vpcLookupRef.name`. Status mirrors last-known `vpcId`/`subnetIds` under `status.aws.network` so they survive dependency loss. Connection Secret (namespace of XR): `endpoint`, `port`, `masterUserSecretArn`.
- Suggested baseline Guardrail (not installed): locked `storageEncrypted: true`, `publiclyAccessible: false`, `manageMasterUserPassword: true`, deletionPolicy allowed `[Retain, Delete]`. Deletion mapping: `Retain` → `deletionProtection: true`; `Delete` → `deletionProtection: false`, `skipFinalSnapshot: false`, `finalSnapshotIdentifier: <name>-final`; `Force` → `deletionProtection: false`, `skipFinalSnapshot: true`.

- [ ] **Step 1: Failing render tests**: `test_waits_for_vpclookup` (no required resource → no MRs, not Ready, message names the VpcLookup), `test_composes_subnetgroup_and_instance` (required VpcLookup status provided), `test_dependency_lost_keeps_observed` (observed SubnetGroup + Instance, no VpcLookup → both still desired, using `status.aws.network` — Review Focus 1), `test_retain_sets_deletion_protection`, `test_force_skips_final_snapshot`, `test_locked_encryption_and_private`.
- [ ] **Step 2: Implement** `require`, `keep_observed`, Database; green; consistency test green.
- [ ] **Step 3: e2e**: seed VPC → VpcLookup → Database Ready (or, if the spike recorded RDS gaps, assert MRs created with expected `forProvider` and mark the readiness check `xfail` with the spike reason); switch `Retain` → `Delete`, reconcile, assert `deletionProtection` false in emulator, delete XR, assert instance gone (Review Focus 3).
- [ ] **Step 4: Docs** incl. the Retain → Force/Delete → delete procedure in USAGE.md (Helm: upgrade then uninstall). **Commit** — `feat: Database XRD (aws) with VpcLookup dependency`

### Task 8: Whole-repo verification

- [ ] **Step 1:** `make down && make up install` from scratch; `make test`, `make render XRD=bucket|vpclookup|database`, `make e2e XRD=bucket|vpclookup|database`, `make check-context` — all green.
- [ ] **Step 2:** Dry-run `add-cloud` on Bucket up to the module-choice prompt only (proves the skill reads; no GCP code written).
- [ ] **Step 3:** `README.md` index lists all three XRDs with links to their docs; remove `docs/spike-results.md` content that's now in TROUBLESHOOTING files (keep a pointer). **Commit** — `chore: verify registry end to end`
