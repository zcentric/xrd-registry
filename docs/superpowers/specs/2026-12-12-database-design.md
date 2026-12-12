# Database XRD — design

Status: decided 2026-12-12. The user chose: one `Database` XRD, AWS RDS + Aurora as two sub-blocks, plus GCP
Cloud SQL now, and the password always in the app's k8s Secret.

## Reference modules (schema reference only)

| Block | Module | Picked when |
|-------|--------|-------------|
| `spec.aws.instance` | `terraform-aws-modules/rds/aws` 7.2.2 | `provider: aws`, `aurora` false/unset |
| `spec.aws.aurora` | `terraform-aws-modules/rds-aurora/aws` 10.4.2 | `provider: aws`, `aurora: true` |
| `spec.gcp.postgresql` | `terraform-google-modules/sql-db/google` 28.4.0 `modules/postgresql` | `provider: gcp`, `engine: postgres` |
| `spec.gcp.mysql` | same, `modules/mysql` | `provider: gcp`, `engine: mysql` |

The sub-block is derived from root fields, not chosen (like Cache's GCP products). CEL rejects a sub-block that
doesn't match (`aws.aurora` without `aurora: true`, `gcp.mysql` with `engine: postgres`). `aws.region` is shared by
both AWS sub-blocks (`spec.aws.region`, required); GCP's region is `spec.gcp.region` (module input `region`).

Providers (Upbound, namespaced): `provider-aws-rds` (Instance, Cluster, ClusterInstance, SubnetGroup,
ParameterGroup, ClusterParameterGroup, OptionGroup, ClusterEndpoint, InstanceRoleAssociation,
ClusterRoleAssociation, ClusterActivityStream), `provider-aws-ec2` (Aurora's security group and rules),
`provider-aws-cloudwatchlogs` (log groups), `provider-aws-appautoscaling` (Aurora replica autoscaling),
`provider-aws-secretsmanager` (master-secret rotation, only with `manageMasterUserPassword`), `provider-gcp-sql`
(DatabaseInstance, Database, User).

## Root fields (same meaning on every cloud)

Mapped by `python/registry/xrds/database/common.py`; a cloud field the consumer set wins (AGENTS.md "Common fields").

| Root | aws.instance | aws.aurora | gcp.postgresql / gcp.mysql |
|------|--------------|------------|----------------------------|
| `engine` (required, immutable): `postgres` \| `mysql` \| `mariadb` | `engine` | `engine` = `aurora-postgresql` / `aurora-mysql` (mariadb: reject) | picks the block (mariadb: reject) |
| `aurora` (immutable, default false) | — | picks the block | `true` rejected |
| `engineVersion` `"16.4"`, `"8.0"` | `engineVersion`; `family` / `majorEngineVersion` derived for created parameter/option groups | `engineVersion` | `databaseVersion` `POSTGRES_16` / `MYSQL_8_0` (rule; exceptions table) |
| `instanceClass` (AWS) / tier (GCP): **not root** — sizes differ per cloud | `instanceClass` (required by validation) | `clusterInstanceClass` (or per-instance) | `tier` |
| `storageGb` | `allocatedStorage` | reject | `diskSize` |
| `highAvailability` | `multiAz` | ≥ 2 instances (`instances` unset → `{one: {}, two: {}}`) | `availabilityType: REGIONAL` |
| `databaseName` | `dbName` | `databaseName` | `dbName` |
| `username` | `username` | `masterUsername` | `userName` |
| `port` | `port` | `port` | reject (Cloud SQL ports are fixed) |
| `backupRetentionDays` | `backupRetentionPeriod` | `backupRetentionPeriod` | `backupConfiguration.enabled: true` + `retainedBackups` (`retentionUnit: COUNT`) |
| `maintenanceWindow {day, startTime}` | `maintenanceWindow` `sun:05:00-sun:06:00` | `preferredMaintenanceWindow` | `maintenanceWindowDay` (1 = Monday) + `maintenanceWindowHour` |
| `networkRef {name, subnets}` (NetworkLookup) | subnet group from the lookup's `<tier>Subnets` (default `database`), or its `databaseSubnetGroupName` | `vpcId` + `subnets` (security group created by the module) | `ipConfiguration.privateNetwork` = `networkId` |
| `encryptionKey` / `encryptionKeyRef` | `kmsKeyId` + `storageEncrypted: true` | `kmsKeyId` + `storageEncrypted: true` | `encryptionKeyName` |

Common status: `status.endpoint`, `status.readerEndpoint` (Aurora reader / GCP first read replica), `status.port`.
Module outputs stay under `status.aws` / `status.gcp`.

## Passwords (user decision: always in the k8s Secret)

The composition composes a Secret `database-<metadata.name>-credentials` (resource key `credentials`) in the XR's
namespace holding generated passwords: `password` (the master / default user), `user-<name>` for each GCP
additional user with `randomPassword` (module default). A password is generated once (32 chars, URL-safe; special
characters only with `gcp.*.enableRandomPasswordSpecial`, like the module) and kept from the observed Secret.
MRs reference it: RDS `Instance.passwordSecretRef`, `Cluster.masterPasswordSecretRef`, Cloud SQL
`User.passwordSecretRef`. MRs that need it are added once the Secret is observed (first reconcile composes the
Secret); live MRs are never dropped.

- AWS `manageMasterUserPassword` (module default **true**) is **unset → false** here: a deliberate deviation, the
  user's choice. Setting it true gives the RDS-managed Secrets Manager secret instead (no `DATABASE_PASSWORD`; the
  Secret gets `DATABASE_PASSWORD_SECRET_ARN`), and the rotation inputs apply.
- Module inputs that carry a password (`password_wo`, `master_password_wo`, `user_password`, `root_password`,
  additional users' `password`) are **unsupported**: secrets never go in an XR spec.
- `deletionPolicy: Retain` keeps the database but the credentials Secret goes with the XR (it is not an MR). USAGE
  says so: copy it first, or reset the password.

## Connection Secret

`database-<metadata.name>`: `DATABASE_HOST`, `DATABASE_PORT`, `DATABASE_NAME`, `DATABASE_USER`,
`DATABASE_PASSWORD`, `DATABASE_URL` (`postgresql://` / `mysql://user:pass@host:port/db`, URL-encoded),
`DATABASE_ENGINE`; `DATABASE_READER_HOST` with a reader; AWS `DATABASE_PASSWORD_SECRET_ARN` with
`manageMasterUserPassword`; GCP `DATABASE_CONNECTION_NAME` (Cloud SQL connector). Required: host, password (or ARN).

## deletionPolicy

| | AWS | GCP |
|-|-----|-----|
| Retain | `deletionProtection: true`; orphaned | `deletionProtection` + `deletionProtectionEnabled: true`; orphaned |
| Delete | protection off, final snapshot `<prefix>-<name>-<8 hex of the XR uid>` (`skipFinalSnapshot: false`) | protection off, `finalBackupConfig.enabled` (module default off → on) |
| Force | protection off, `skipFinalSnapshot: true`, `deleteAutomatedBackups` | protection off, no final backup |

A consumer value for `deletionProtection` / `skipFinalSnapshot` contradicting the policy is rejected (`ValueError`).

## Unsupported, with reasons (besides passwords)

- IAM-role creation (`create_monitoring_role`, `monitoring_role_*`, aurora `iam_role_*`): app XRs don't create IAM
  roles; pass `monitoringRoleArn`.
- TF-only: `timeouts`, `*_timeouts`, `*_timeout`, `module_depends_on`, `putin_khuylo`, `create*` toggles of the
  whole thing, `*_use_name_prefix` / `use_identifier_prefix` / `random_instance_name` (names are fixed),
  `identifier` / `name` (= `spec.name`), `tags` (= `spec.tags`), `project_id` (setting `gcpProject`).
- Anything with no Upbound MR (checked per input in reference.yaml).

## Tests

Render: each sub-block minimal + full, root mapping and rejections, password Secret flow (first pass only the
Secret; live DB kept when the Secret is missing), deletionPolicy per cloud, baseline Guardrail, org tags.
e2e (aws-emulator supports instances, clusters and cluster instances): instance Ready with Secret that connects
(host/port/password present), Aurora cluster + 2 instances Ready, baseline, violation, Retain.
