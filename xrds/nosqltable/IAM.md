# NoSqlTable — IAM

## AWS

Crossplane acts in the AWS account it runs in via `ClusterProviderConfig/default`
(IRSA / EKS Pod Identity on the provider pods).

## Provider policy: [iam/provider-policy.json](iam/provider-policy.json)

Changes and deletes only tables and scalable targets tagged `managed-by=crossplane` (AGENTS.md
"Provider IAM"). DynamoDB evaluates `aws:RequestTag` on `CreateTable`/`TagResource` and
`aws:ResourceTag` on table actions; Application Auto Scaling the same on scalable targets. The
provider sends the tags in the `CreateTable` / `RegisterScalableTarget` request.

| Statement | Allows | Scoped by |
|-----------|--------|-----------|
| `Read` | `dynamodb:Describe*`, `List*`, `GetResourcePolicy`; `application-autoscaling:Describe*`, `ListTagsForResource`; `s3:GetObject`, `s3:ListBucket` (S3 import source) | — (reads only) |
| `TableCreateOnlyTagged` | `dynamodb:CreateTable`, `TagResource` | request carries `managed-by=crossplane` |
| `TableManageOnlyTagged` | `dynamodb:UpdateTable` (capacity, GSIs, streams, SSE, replicas, deletion protection), `DeleteTable`, `UpdateContinuousBackups` (PITR), `UpdateTimeToLive`, `PutResourcePolicy`, `DeleteResourcePolicy`, `TagResource`, `UntagResource` | table's `managed-by=crossplane` tag |
| `PopulateNewTables` | `dynamodb:RestoreTableToPointInTime`, `RestoreTableFromBackup`, `ImportTable`, `CreateTableReplica`, `DeleteTableReplica`, and the item actions (`Scan`, `Query`, `GetItem`, `PutItem`, `UpdateItem`, `DeleteItem`, `BatchWriteItem`) these need on the new table; `logs:` writes to `/aws-dynamodb/*` (import logs) | — (see Limits) |
| `ScalingTargetCreateTagged` | `application-autoscaling:RegisterScalableTarget`, `TagResource` | request carries `managed-by=crossplane` |
| `ScalingManageOnlyTagged` | `application-autoscaling:RegisterScalableTarget`, `DeregisterScalableTarget`, `PutScalingPolicy`, `DeleteScalingPolicy`, `TagResource`, `UntagResource` | scalable target's `managed-by=crossplane` tag |
| `ServiceLinkedRole` | `iam:CreateServiceLinkedRole` | `iam:AWSServiceName` = `replication.dynamodb.amazonaws.com` (global tables), `dynamodb.application-autoscaling.amazonaws.com` |
| `KeepManagedByTag` (Deny) | removing the `managed-by` tag | — |
| `NoOtherManagedByValue` (Deny) | creating or tagging with `managed-by` other than `crossplane` | — |
| `NoClaimingOthers` (Deny) | tagging a table / target whose `managed-by` is another value | — |

Checked with `make iam-check` (`hack/iamcheck.py`): every action, resource and condition key exists.

### Limits

- `PopulateNewTables` is unscoped: a restore, an S3 import and a new replica write items into a table that has
  no tags yet (DynamoDB's restore / import / replica requests carry none; the provider tags afterwards). It also
  lets the provider read and write items in **any** table of the account. If teams don't restore, import or
  replicate through XRs, remove the statement and forbid those fields in a Guardrail (`aws.restoreSourceName`,
  `aws.restoreSourceTableArn`, `aws.importTable`, `aws.replicaRegions`).
- A table with **no** `managed-by` tag can be claimed: `TagResource` with `managed-by=crossplane` passes
  `TableCreateOnlyTagged`. An SCP that denies `dynamodb:TagResource` with `aws:RequestTag/managed-by` to every
  principal but Crossplane's closes that.
- KMS: the policy has no KMS statement. A customer-managed key (`encryptionKey.aws`,
  `serverSideEncryptionKmsKeyArn`, replica `kmsKeyArn`) must allow the provider role `kms:DescribeKey`,
  `kms:CreateGrant` (with `kms:ViaService` = `dynamodb.<region>.amazonaws.com`) and `kms:Decrypt` in its key policy.
- Application Auto Scaling creates the target-tracking CloudWatch alarms and changes table capacity through its
  service-linked role, not the provider's.

## GCP

Crossplane works in the GCP project of `ClusterProviderConfig/default`. Give its service account, in
that project:

| Role | For |
|------|-----|
| `roles/datastore.owner` | Firestore databases (create, update, delete), composite indexes, field TTL / index settings |
| `roles/cloudkms.viewer` | only with `kmsKeyName`: the key itself must grant `roles/cloudkms.cryptoKeyEncrypterDecrypter` to the Firestore service agent (`service-<project-number>@gcp-sa-firestore.iam.gserviceaccount.com`) |

### Limits

- **No equivalent of the AWS `managed-by` scoping.** Firestore databases have no labels, and GCP IAM conditions
  can't match them anyway. To limit what the provider can touch, give Crossplane its own project, or an IAM
  condition on a database name prefix.
- Not checked against real GCP: there is no GCP emulator. GCP is covered by render tests only.

## Apps

The connection Secret holds no credentials. An app needs, in its own role / service account: AWS
`dynamodb:GetItem`/`PutItem`/`Query`/… on `NOSQLTABLE_ARN` (and its indexes, `<arn>/index/*`; stream reads on
`NOSQLTABLE_STREAM_ARN`), plus `kms:Decrypt`/`kms:GenerateDataKey` with a customer key; GCP `roles/datastore.user`
(IAM condition on the database name to narrow it).

## Function permissions

None: the function makes no cloud calls for NoSqlTable.
