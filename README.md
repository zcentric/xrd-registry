# XRD Registry

Crossplane v2 XRDs (`platform.zcentric.com/v1alpha1`) for app teams: a short,
cross-cloud spec in your Helm chart, platform policy enforced underneath.

- How XRDs are built and tested: [AGENTS.md](AGENTS.md)
- Design: [docs/superpowers/specs/2026-12-11-xrd-registry-design.md](docs/superpowers/specs/2026-12-11-xrd-registry-design.md)

## XRDs

| Kind | Clouds | Type |
|------|--------|------|
| [Bucket](xrds/bucket/README.md) | aws | resource |
| [Cache](xrds/cache/README.md) | aws, gcp | resource (needs a NetworkLookup) |
| [Queue](xrds/queue/README.md) | aws, gcp | resource |
| [Topic](xrds/topic/README.md) | aws, gcp | resource |
| [Database](xrds/database/README.md) | aws (RDS, Aurora), gcp (Cloud SQL) | resource |
| [Registry](xrds/registry/README.md) | aws (ECR), gcp (Artifact Registry) | resource |
| [Certificate](xrds/certificate/README.md) | aws, gcp | resource |
| [NoSqlTable](xrds/nosqltable/README.md) | aws, gcp | resource |
| [DnsRecord](xrds/dnsrecord/README.md) | aws (Route53), gcp (Cloud DNS) | resource (needs a ZoneLookup) |
| [FileShare](xrds/fileshare/README.md) | aws (EFS), gcp (Filestore) | resource |
| [NetworkLookup](xrds/networklookup/README.md) | aws, gcp | data source |
| [KeyLookup](xrds/keylookup/README.md) | aws, gcp | data source |
| [ZoneLookup](xrds/zonelookup/README.md) | aws, gcp | data source |
| [Guardrail](xrds/guardrail/README.md) | — | platform policy (cluster-scoped) |

## Building on the registry

Teams can compose registry XRs in their own XRDs; the Guardrails still apply to every Bucket,
Queue or Cache they create. Example: [examples/upload-events](examples/upload-events/README.md),
an `UploadBucket` that sends a bucket's object events to a queue. To design your own, ask Claude Code
(the `custom-xrd` skill asks the design questions and follows the rules the example shows).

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
| [Queue](xrds/queue/examples/guardrail-baseline.yaml) | AWS encryption at rest (SQS-managed unless a key is set), no `allowAll` redrive into a dead-letter queue, no project-wide Pub/Sub grants from a queue (GCP), `deletionPolicy` Retain or Delete | a dead-letter queue after 5 deliveries, kept 14 days on AWS, `Retain` | [USAGE](xrds/queue/USAGE.md#baseline-guardrail) |
| [Topic](xrds/topic/examples/guardrail-baseline.yaml) | SHA256 message signatures (AWS), no project-wide Pub/Sub grants from a topic (GCP), `deletionPolicy` Retain or Delete | AWS encryption at rest with `alias/aws/sns` unless a key is set, `Retain` | [USAGE](xrds/topic/USAGE.md#baseline-guardrail) |
| [Database](xrds/database/examples/guardrail-baseline.yaml) | AWS encryption at rest, no public endpoint, automatic minor upgrades, tags copied to snapshots; GCP TLS-only connections; `deletionPolicy` Retain or Delete | 7 days of automated backups, `Retain` | [USAGE](xrds/database/USAGE.md#baseline-guardrail) |
| [Registry](xrds/registry/examples/guardrail-baseline.yaml) | ECR scan on push, no ECR Public repositories, `deletionPolicy` Retain or Delete | immutable image tags on both clouds, `Retain` | [USAGE](xrds/registry/USAGE.md#baseline-guardrail) |
| [Certificate](xrds/certificate/examples/guardrail-baseline.yaml) | DNS validation, certificate transparency logging on and no exportable certificates (AWS), no 1024-bit RSA keys, `deletionPolicy` Retain or Delete | ECDSA P-256 keys (AWS), `Retain` | [USAGE](xrds/certificate/USAGE.md#baseline-guardrail) |
| [DnsRecord](xrds/dnsrecord/examples/guardrail-baseline.yaml) | no NS/SOA records, never overwrite an existing record (AWS), `deletionPolicy` Retain or Delete | TTL 300, `Retain` | [USAGE](xrds/dnsrecord/USAGE.md#baseline-guardrail) |
| [FileShare](xrds/fileshare/examples/guardrail-baseline.yaml) | AWS encryption at rest, file system policy always attached with TLS required (no lockout bypass), mount targets in the XR's own security group; `deletionPolicy` Retain or Delete | AWS Backup on, `Retain` | [USAGE](xrds/fileshare/USAGE.md#baseline-guardrail) |
| [NoSqlTable](xrds/nosqltable/examples/guardrail-baseline.yaml) | point-in-time recovery on (both clouds), KMS encryption at rest (AWS), `deletionPolicy` Retain or Delete | on-demand capacity (AWS), `Retain` | [USAGE](xrds/nosqltable/USAGE.md#baseline-guardrail) |

GCP Memcached has neither TLS nor auth, so the Cache baseline rejects it unless an
exception ignores `transitEncryption` and `auth` and the cache sets both to `false`.

### Customer-managed keys

The baselines carry a commented lock for a customer-managed key, used for
encryption at rest (S3 SSE-KMS; ElastiCache / Memorystore CMEK; SQS / SNS / Pub/Sub):

- `encryptionKey: { aws: <key ARN>, gcp: <key name> }`: one key per cloud. Keys are
  regional, so use one Guardrail per region, scoped with `namespaceSelector`.
- `encryptionKeyRef: { name: platform-key }`: each XR uses the
  [KeyLookup](xrds/keylookup/README.md) of that name in its own namespace, so one
  Guardrail covers every region. The XR waits until the KeyLookup is Ready.

An XR naming a different key is rejected.
