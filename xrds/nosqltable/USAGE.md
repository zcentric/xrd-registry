# NoSqlTable — Usage

## Shared fields

| Field | Required | Default | Description |
|-------|----------|---------|-------------|
| `spec.name` | yes | | Names the table (AWS: the DynamoDB table; GCP: the Firestore database id). Lowercase, digits and `-`, 3–63 characters; on GCP 4–63 and starting with a letter. Immutable. |
| `spec.provider` | yes | | `aws` or `gcp`. Immutable. Needs the matching `spec.aws` / `spec.gcp` block. |
| `spec.pointInTimeRecovery` | no | module default (AWS off, GCP on) | Continuous backups for point-in-time restore. AWS → `aws.pointInTimeRecoveryEnabled`; GCP → `gcp.pointInTimeRecoveryEnablement` (`POINT_IN_TIME_RECOVERY_ENABLED`/`_DISABLED`). A cloud field you set wins. |
| `spec.encryptionKeyRef.name` | no | — | A [KeyLookup](../keylookup/USAGE.md) in this namespace: its key fills `encryptionKey.<cloud>` (if both are set they must be the same key). Waits, keeping what exists, while the lookup isn't ready. |
| `spec.encryptionKey.aws` / `.gcp` | no | — | Customer-managed key at rest; the table uses its own cloud's entry. AWS: key ARN (not an alias: DynamoDB reports the key ARN back) in the table's region → `aws.serverSideEncryptionKmsKeyArn` and `aws.serverSideEncryptionEnabled: true`. GCP: `projects/…/locations/<loc>/keyRings/…/cryptoKeys/…` → `gcp.kmsKeyName`; `<loc>` is the database location, or `us` for `nam5`/`nam7`, `europe` for `eur3`. Usually locked by the platform's Guardrail. |
| `spec.tags` | no | `{}` | AWS tags on the table and scaling targets (the module also sets `Name=<name>`). Firestore databases have no labels: ignored on GCP. The platform sets `managed-by`, `xr-namespace` and `xr-name`; setting them yourself is rejected. |
| `spec.deletionPolicy` | no | Guardrail default, else `Retain` | Also sets deletion protection. See [Deletion](#deletion). |
| `spec.writeConnectionSecretToRef.name` | no | `nosqltable-<metadata.name>` | Name of the Secret apps read. See [Connection Secret](#connection-secret). |

## `spec.aws`

Every input of `terraform-aws-modules/dynamodb-table/aws@5.5.3` (except `name`, `tags`, `create_table`,
`timeouts`), camelCased, with the module's nesting; the module's `any`/`map(string)` inputs are typed from
how `main.tf` reads them. Module defaults apply when a field is unset; a Guardrail `defaults` or `locked`
value takes precedence over them. `region` is required. These rules follow the module:

- `attributes` lists only key attributes (`hashKey`, `rangeKey`, index keys), each `{name, type: S|N|B}`.
- `globalSecondaryIndexes[]`: `name`, `hashKey`, optional `rangeKey`, `projectionType` (`ALL`/`KEYS_ONLY`/`INCLUDE`),
  `nonKeyAttributes`, `readCapacity`/`writeCapacity` (provisioned), `onDemandThroughput`, `warmThroughput`.
  `localSecondaryIndexes[]`: `name`, `rangeKey`, `projectionType`, `nonKeyAttributes` (creation only).
- `billingMode` defaults to `PAY_PER_REQUEST`; `PROVISIONED` needs `readCapacity`/`writeCapacity`.
- `autoscalingEnabled: true` (provisioned tables) creates an Application Auto Scaling target + target-tracking policy
  for `autoscalingRead` / `autoscalingWrite` (`maxCapacity` required; the minimum is `readCapacity` / `writeCapacity`)
  and for each `autoscalingIndexes.<gsi>` (`readMinCapacity`, `readMaxCapacity`, `writeMinCapacity`, `writeMaxCapacity`).
  `scaleInCooldown`, `scaleOutCooldown`, `targetValue` come from the entry, else `autoscalingDefaults` (module: 0, 0, 70).
  The table's `readCapacity`/`writeCapacity` are then set at creation only (`spec.initProvider`), so the autoscaler owns
  them; `ignoreChangesGlobalSecondaryIndex: true` does the same for `globalSecondaryIndexes` and, as in the module,
  drops `importTable`, `onDemandThroughput`, `warmThroughput` and per-GSI throughput. `globalTableWitness` is only
  sent without autoscaling (the module's other variants don't have it).
- `streamEnabled: true` needs `streamViewType`; the stream ARN is in the Secret and status.
- `ttlEnabled` / `ttlAttributeName` (attribute holding the expiry epoch seconds).
- `deletionProtectionEnabled` follows `deletionPolicy`; set it only to the same value.
- `serverSideEncryptionEnabled: true` uses the AWS-managed key `alias/aws/dynamodb` unless `serverSideEncryptionKmsKeyArn`
  (or `encryptionKey.aws`) names one; a key with `serverSideEncryptionEnabled: false` is rejected.
- `resourcePolicy`: a JSON policy; `__DYNAMODB_TABLE_ARN__` is replaced with the table ARN. Applied once the table exists.
- `replicaRegions[]` (`regionName`, `kmsKeyArn`, `propagateTags`, `pointInTimeRecovery`, `deletionProtectionEnabled`,
  `consistencyMode`) make it a global table (needs `streamEnabled` with `NEW_AND_OLD_IMAGES`).
- `restoreSourceName` / `restoreSourceTableArn` + `restoreDateTime` / `restoreToLatestTime` create the table from a
  point-in-time restore; `importTable` (`inputFormat`, `bucket`, `keyPrefix`, …) creates it from S3. Creation only.

## `spec.gcp`

Every input of `GoogleCloudPlatform/firestore/google@0.4.0` except `project_id` (registry setting `gcpProject`),
`database_id` (`spec.name`), `deletion_policy` (`spec.deletionPolicy`) and `backup_schedule_configuration`
(no MR). `location` is required (`nam5`, `eur3`, or a region such as `us-east1`).

- `databaseType`: `FIRESTORE_NATIVE` (module default) or `DATASTORE_MODE`; `databaseEdition`: `STANDARD`/`ENTERPRISE`;
  `concurrencyMode`: `PESSIMISTIC` (default), `OPTIMISTIC`, `OPTIMISTIC_WITH_ENTITY_GROUPS`.
- `pointInTimeRecoveryEnablement` (module default enabled), `kmsKeyName` (CMEK; creation only).
- `deleteProtectionState` follows `deletionPolicy`; set it only to the same value.
- `compositeIndexConfiguration[]`: `indexId`, `collection`, `queryScope` (default `COLLECTION`), `apiScope` (default
  `ANY_API`), `density`, `multikey`, `fields[]` with `fieldPath` and exactly one of `order`, `arrayConfig`, `vectorConfig.dimension`.
- `fieldConfiguration[]`: `collection`, `field`, `ttlEnabled`, and `ascending…` / `descending…` / `arrayIndexQueryScope`
  lists. As in the module, a field entry always replaces the field's single-field indexes: an entry with no scopes
  turns indexing off for that field.

Indexes and fields are created once the database exists.

## Examples

### Minimal (AWS)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: NoSqlTable
metadata:
  name: orders
  namespace: default
spec:
  name: example-orders
  provider: aws
  aws:
    region: us-east-1
    hashKey: id
    attributes:
    - { name: id, type: S }
```

### Full (AWS)

```yaml
# Provisioned table with a GSI, an LSI, streams, TTL, autoscaling and a resource policy.
apiVersion: platform.zcentric.com/v1alpha1
kind: NoSqlTable
metadata:
  name: orders-full
  namespace: default
spec:
  name: example-orders-full
  provider: aws
  tags:
    team: orders
  deletionPolicy: Delete
  pointInTimeRecovery: true            # root field: aws.pointInTimeRecoveryEnabled
  writeConnectionSecretToRef:
    name: orders-table
  aws:
    region: us-east-1
    billingMode: PROVISIONED
    readCapacity: 5
    writeCapacity: 5
    hashKey: customerId
    rangeKey: orderId
    attributes:
    - { name: customerId, type: S }
    - { name: orderId, type: S }
    - { name: status, type: S }
    - { name: createdAt, type: N }
    globalSecondaryIndexes:
    - name: by-status
      hashKey: status
      rangeKey: createdAt
      projectionType: INCLUDE
      nonKeyAttributes: [total]
      readCapacity: 5
      writeCapacity: 5
    localSecondaryIndexes:
    - name: by-created
      rangeKey: createdAt
      projectionType: KEYS_ONLY
    pointInTimeRecoveryPeriodInDays: 14
    serverSideEncryptionEnabled: true   # AWS-managed key (alias/aws/dynamodb)
    streamEnabled: true
    streamViewType: NEW_AND_OLD_IMAGES
    ttlEnabled: true
    ttlAttributeName: expiresAt
    tableClass: STANDARD
    autoscalingEnabled: true
    autoscalingDefaults: { scaleInCooldown: 60, scaleOutCooldown: 60, targetValue: 70 }
    autoscalingRead: { maxCapacity: 50 }
    autoscalingWrite: { maxCapacity: 50, targetValue: 60 }
    autoscalingIndexes:
      by-status: { readMinCapacity: 5, readMaxCapacity: 20, writeMinCapacity: 5, writeMaxCapacity: 20 }
    resourcePolicy: |
      {"Version": "2012-10-17", "Statement": [{"Sid": "OrdersServiceRead", "Effect": "Allow",
        "Principal": {"AWS": "arn:aws:iam::111122223333:role/orders-service"},
        "Action": ["dynamodb:GetItem", "dynamodb:Query"], "Resource": "__DYNAMODB_TABLE_ARN__"}]}
```

### Minimal (GCP)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: NoSqlTable
metadata:
  name: orders
  namespace: default
spec:
  name: example-orders
  provider: gcp
  gcp:
    location: nam5
```

### Full (GCP)

```yaml
# Datastore-mode database with a composite index, a TTL field and a field excluded from indexing.
apiVersion: platform.zcentric.com/v1alpha1
kind: NoSqlTable
metadata:
  name: orders-full
  namespace: default
spec:
  name: example-orders-full
  provider: gcp
  deletionPolicy: Delete
  pointInTimeRecovery: true            # root field: gcp.pointInTimeRecoveryEnablement
  gcp:
    location: us-east1
    databaseType: DATASTORE_MODE
    concurrencyMode: OPTIMISTIC
    compositeIndexConfiguration:
    - indexId: orders-by-status
      collection: orders
      fields:
      - { fieldPath: status, order: ASCENDING }
      - { fieldPath: createdAt, order: DESCENDING }
    fieldConfiguration:
    - collection: orders
      field: expiresAt
      ttlEnabled: true
    - collection: orders
      field: payload                   # no scopes: single-field indexing off for this field
```

### Baseline Guardrail

The platform team's policy; this suggestion is not installed by the chart.

```yaml
# Suggested baseline for NoSqlTable. A starting point for the platform team; not installed by the chart.
apiVersion: platform.zcentric.com/v1alpha1
kind: Guardrail
metadata:
  name: nosqltable-baseline
spec:
  target:
    kind: NoSqlTable
  locked:
    # continuous backups (point-in-time restore) on every table, both clouds
    pointInTimeRecovery: true
    # customer-managed keys at rest: uncomment with your keys (one region per Guardrail for AWS; scope it with
    # namespaceSelector). Each table uses its own cloud's entry.
    # encryptionKey:
    #   aws: arn:aws:kms:us-east-1:111122223333:key/1234abcd-12ab-34cd-56ef-1234567890ab
    #   gcp: projects/my-project/locations/us/keyRings/platform/cryptoKeys/tables
    # Or, for every region at once: each table uses its namespace's KeyLookup named platform-key.
    # encryptionKeyRef: { name: platform-key }
    aws:
      # encrypt with a KMS key (the AWS-managed alias/aws/dynamodb unless a customer key is set): key use shows in CloudTrail
      serverSideEncryptionEnabled: true
  defaults:
    aws:
      # on-demand capacity unless the team chooses provisioned
      billingMode: PAY_PER_REQUEST
  forbidden: {}
  deletionPolicy:
    allowed: [Retain, Delete]
    default: Retain
  exceptions: []
```

With it, a table that sets nothing gets point-in-time recovery, KMS encryption at rest (`alias/aws/dynamodb`, or the
customer key from `encryptionKey`), on-demand capacity on AWS, and `Retain` (deletion protection on). These are rejected:

```yaml
spec:
  aws:
    region: us-east-1
    serverSideEncryptionEnabled: false
# GuardrailViolation: spec.aws.serverSideEncryptionEnabled is locked to True by Guardrail nosqltable-baseline (got False)
---
spec:
  pointInTimeRecovery: false      # or aws.pointInTimeRecoveryEnabled: false / gcp.pointInTimeRecoveryEnablement: …_DISABLED
# GuardrailViolation: spec.pointInTimeRecovery is locked to True by Guardrail nosqltable-baseline (got False)
---
spec:
  deletionPolicy: Force
# GuardrailViolation: spec.deletionPolicy 'Force' is not allowed by Guardrail nosqltable-baseline (allowed: Delete, Retain)
```

### In a Helm chart

```yaml
# templates/table.yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: NoSqlTable
metadata:
  name: {{ .Release.Name }}
spec:
  name: {{ .Release.Name }}-{{ .Release.Namespace }}
  provider: {{ .Values.table.provider | default "aws" }}
  {{- with .Values.table.aws }}
  aws: {{- toYaml . | nindent 4 }}
  {{- end }}
  {{- with .Values.table.gcp }}
  gcp: {{- toYaml . | nindent 4 }}
  {{- end }}
---
# in the Deployment
envFrom:
- secretRef:
    name: nosqltable-{{ .Release.Name }}
```

## Connection Secret

`nosqltable-<metadata.name>` (or `spec.writeConnectionSecretToRef.name`), written once the table exists. No
credentials: apps use their own role / service account.

| Key | AWS | GCP |
|-----|-----|-----|
| `NOSQLTABLE_NAME` | table name | database id |
| `NOSQLTABLE_REGION` | region | location |
| `NOSQLTABLE_ARN` | table ARN | — |
| `NOSQLTABLE_STREAM_ARN` | stream ARN (with `streamEnabled`) | — |
| `NOSQLTABLE_ID`, `NOSQLTABLE_PROJECT` | — | `projects/<p>/databases/<id>`, project |

## Deletion

| `deletionPolicy` | While it exists | When the XR is deleted |
|------------------|-----------------|------------------------|
| `Delete` | deletion protection off | deleted in the cloud with all data (no final backup) |
| `Retain` (default) | deletion protection **on** (`deletionProtectionEnabled` / `DELETE_PROTECTION_ENABLED`) | **left in the cloud** (table, policy, scaling; database, indexes, fields) |
| `Force` | deletion protection off | same as `Delete` (nothing else to bypass) |

To delete a `Retain` table: set `deletionPolicy: Delete`, wait until the XR is `SYNCED=True` (protection is
then off), then delete the XR. With Helm: `helm upgrade` with the new value, then `helm uninstall`. The suggested
baseline forbids `Force`. Point-in-time backups end with the table; take an on-demand backup first if you need one.

## Status

| Field | Description |
|-------|-------------|
| `status.message` | Human-readable state / error |
| `status.aws.tableArn`, `tableId`, `tableStreamArn`, `tableStreamLabel` | The table (module outputs) |
| `status.aws.tableReplicas`, `tableReplicaArns`, `tableReplicaStreamArns`, `tableReplicaStreamLabels` | Per replica region |
| `status.gcp.databaseResourceId`, `databaseId` | Database id, `projects/<p>/databases/<id>` |
| `status.gcp.compositeIndexIds`, `fieldIds` | Every index / field |
| `status.guardrails` | Guardrails applied and exceptions used |
