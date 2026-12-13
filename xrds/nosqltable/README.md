# NoSqlTable

A serverless key-value / document store: an Amazon DynamoDB table on AWS, a Firestore database
(Native or Datastore mode) on GCP. App teams give a name, a cloud and their keys or indexes; the
composition builds the table, its indexes, autoscaling and resource policy, and writes a Secret with
where the table is.

On GCP a DynamoDB table's counterpart is a **Firestore database**: Firestore's unit of provisioning,
with the same serverless pay-per-use model, point-in-time recovery, customer-managed keys and
deletion protection. Collections inside it are created by the app on first write; the XR only
declares composite indexes and per-field settings (TTL, single-field indexing). Bigtable was not
chosen: it needs a node-provisioned instance and has no point-in-time recovery.

The settings that mean the same on both clouds sit at the root of the spec (`pointInTimeRecovery`,
`encryptionKey`, `encryptionKeyRef`, `deletionPolicy`); the cloud block (`aws:`, `gcp:`) holds every
input of the reference module, and a field set there wins over the root field it maps from.

## Minimal example

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: NoSqlTable
metadata: { name: orders, namespace: my-team }
spec:
  name: my-team-orders
  provider: aws
  aws:
    region: us-east-1
    hashKey: id
    attributes:
    - { name: id, type: S }
```

Apps read `NOSQLTABLE_NAME` / `NOSQLTABLE_ARN` from the Secret `nosqltable-orders` (see USAGE.md).

## What gets created

| Cloud | Resources |
|-------|-----------|
| aws | `Table` (DynamoDB, named `<name>`), `ResourcePolicy` with `aws.resourcePolicy`, and with `aws.autoscalingEnabled` an Application Auto Scaling `Target` + `Policy` per table read/write (`autoscalingRead`/`autoscalingWrite`) and per index read/write (`autoscalingIndexes`) |
| gcp | `Database` (Firestore, id `<name>`), an `Index` per `compositeIndexConfiguration` entry, a `Field` per `fieldConfiguration` entry |

Modelled on `terraform-aws-modules/dynamodb-table/aws@5.5.3` and `GoogleCloudPlatform/firestore/google@0.4.0`
(see [reference.yaml](reference.yaml)). AWS uses `provider-aws-dynamodb` and `provider-aws-appautoscaling`;
GCP uses `provider-gcp-firestore`. Not modelled: the Firestore module's `backup_schedule_configuration`
(provider-gcp has no namespaced MR for backup schedules) and the AWS module's Terraform `timeouts`.

## Guardrails

The platform team decides policy by deploying `Guardrail` resources (see the root README). A
suggested baseline is in [examples/guardrail-baseline.yaml](examples/guardrail-baseline.yaml), not
installed by default. In plain words it: turns point-in-time recovery on for every table on both
clouds, encrypts DynamoDB tables with a KMS key (the AWS-managed one unless the team gives its own),
defaults DynamoDB to on-demand capacity, and allows only `Retain` or `Delete`. A customer-managed key
can be locked in it (commented out). USAGE.md quotes it with examples.

## Dependencies

None. Optional: a [KeyLookup](../keylookup/README.md) via `spec.encryptionKeyRef` for a
customer-managed key.

See [USAGE.md](USAGE.md), [IAM.md](IAM.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
