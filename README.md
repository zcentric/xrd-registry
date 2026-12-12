# XRD Registry

Crossplane v2 XRDs (`platform.zcentric.com/v1alpha1`) for app teams: a short,
cross-cloud spec in your Helm chart, platform policy enforced underneath.

- How XRDs are built and tested: [AGENTS.md](AGENTS.md)
- Design: [docs/superpowers/specs/2026-12-11-xrd-registry-design.md](docs/superpowers/specs/2026-12-11-xrd-registry-design.md)

## XRDs

| Kind | Clouds | Type | Docs |
|------|--------|------|------|
| [Bucket](xrds/bucket/README.md) | aws | resource | README, USAGE, IAM, TROUBLESHOOTING |
| [Cache](xrds/cache/README.md) | aws, gcp | resource (needs a NetworkLookup) | README, USAGE, IAM, TROUBLESHOOTING |
| [NetworkLookup](xrds/networklookup/README.md) | aws, gcp | data source | README, USAGE, IAM, TROUBLESHOOTING |
| [KeyLookup](xrds/keylookup/README.md) | aws, gcp | data source | README, USAGE, IAM, TROUBLESHOOTING |
| [Guardrail](xrds/guardrail/README.md) | — | platform policy (cluster-scoped) | README, USAGE, IAM, TROUBLESHOOTING |

## Guardrails

Platform policy is data, not code: the platform team deploys cluster-scoped
[`Guardrail`](xrds/guardrail/README.md)s that target a kind (optionally only some
namespaces). Each one can `lock` fields, set `defaults`, `forbid` values, limit
`deletionPolicy`, and grant named `exceptions` (recorded in the XR's status).
A consumer who sets a locked or forbidden value is rejected at reconcile, not at
admission: `kubectl apply` succeeds and the XR reports `GuardrailViolation`
with the field, the required value and the Guardrail. Nothing is silently overridden.

Each resource XRD ships a suggested baseline in `examples/guardrail-baseline.yaml`.
The chart does **not** install them; copy and adapt.

| Baseline | Enforces (locked / forbidden) | Defaults | Details |
|----------|-------------------------------|----------|---------|
| [Bucket](xrds/bucket/examples/guardrail-baseline.yaml) | no public access or public ACLs, `BucketOwnerEnforced`, HTTPS only with TLS 1.2+, `deletionPolicy` Retain or Delete | versioning, AES256 with Bucket Keys, `Retain` | [USAGE](xrds/bucket/USAGE.md#baseline-guardrail) |
| [Cache](xrds/cache/examples/guardrail-baseline.yaml) | TLS in transit, auth, high availability, AWS at-rest encryption and its own security group, no `preferred` TLS mode, no EOL engines (2.8–5.0), `deletionPolicy` Retain or Delete | Sunday 06:00 maintenance window with pending updates applied, daily snapshots (AWS 7 days, GCP Redis RDB every 12h), `Retain` | [USAGE](xrds/cache/USAGE.md#baseline-guardrail) |

GCP Memcached has neither TLS nor auth, so the Cache baseline rejects it unless an
exception ignores `transitEncryption` and `auth` and the cache sets both to `false`.

### Customer-managed keys

Both baselines carry a commented lock for a customer-managed key, used for
encryption at rest (S3 SSE-KMS; ElastiCache / Memorystore CMEK):

- `encryptionKey: { aws: <key ARN>, gcp: <key name> }`: one key per cloud. Keys are
  regional, so use one Guardrail per region, scoped with `namespaceSelector`.
- `encryptionKeyRef: { name: platform-key }`: each XR uses the
  [KeyLookup](xrds/keylookup/README.md) of that name in its own namespace, so one
  Guardrail covers every region. The XR waits until the KeyLookup is Ready.

An XR naming a different key is rejected.
