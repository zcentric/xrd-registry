# Queue — Usage

## Shared fields

| Field | Required | Default | Description |
|-------|----------|---------|-------------|
| `spec.name` | yes | | Names the queue (AWS: `<name>` or `<name>.fifo`; GCP: the topic and its default pull subscription) and the dead-letter queue `<name>-dlq`. Lowercase, digits and `-`, 3–63 characters; on GCP it must start with a letter. Immutable. |
| `spec.provider` | yes | | `aws` or `gcp`. Immutable. Needs the matching `spec.aws` / `spec.gcp` block (`spec.gcp` may be `{}`). |
| `spec.encryptionKeyRef.name` | no | — | A [KeyLookup](../keylookup/USAGE.md) in this namespace: its key fills `encryptionKey.<cloud>` (if both are set they must be the same key). Waits, keeping what exists, while the lookup isn't ready. |
| `spec.encryptionKey.aws` / `.gcp` | no | — | Customer-managed key for messages at rest; the queue uses its own cloud's entry. AWS: key or alias ARN in the queue's region → `aws.kmsMasterKeyId` (the dead-letter queue uses it too unless `aws.dlqKmsMasterKeyId` is set). GCP: `projects/…/locations/<loc>/keyRings/…/cryptoKeys/…` → `gcp.topicKmsKeyName` (and the dead-letter topic). Usually locked by the platform's Guardrail. |
| `spec.tags` | no | `{}` | AWS tags / GCP labels on every resource. The platform sets `managed-by`, `xr-namespace` and `xr-name`; setting them yourself is rejected. |
| `spec.deletionPolicy` | no | Guardrail default, else `Retain` | See [Deletion](#deletion). |
| `spec.writeConnectionSecretToRef.name` | no | `queue-<metadata.name>` | Name of the Secret apps read. See [Connection Secret](#connection-secret). |

## Root fields: the same on every cloud

On GCP a Queue is a Pub/Sub topic plus a **default pull subscription** with the same name:
apps publish to the topic and pull from that subscription. The root fields describe that
subscription. **A cloud field you set wins over the root field it maps from.** Root and cloud
field both unset → the cloud's default.

| Field | AWS | GCP |
|-------|-----|-----|
| `fifo` (default false; immutable once set) | `fifoQueue`; the names get `.fifo` | `subscription.enableMessageOrdering` + `subscription.enableExactlyOnceDelivery` (publishers set an ordering key) |
| `visibilityTimeoutSeconds`: 0–43200 | `visibilityTimeoutSeconds` (SQS default 30) | `subscription.ackDeadlineSeconds`, 10–600 (default 10); outside that range **rejected** |
| `messageRetentionSeconds`: 60–1209600 | `messageRetentionSeconds` (SQS default 345600 = 4 days) | `subscription.messageRetentionDuration` `"<n>s"`, 600–604800 (default 7 days); outside **rejected** |
| `deadLetterQueue` (default false) | `createDlq`: a second queue `<name>-dlq` with a redrive policy, and a redrive allow policy on it naming only this queue | `createDeadLetterTopic`: topic and pull subscription `<name>-dlq`, used as `subscription.deadLetterTopic` (unless you set one) |
| `maxReceiveCount` (default 5; needs `deadLetterQueue`) | `redrivePolicy.maxReceiveCount`, 1–1000 | `subscription.maxDeliveryAttempts`, 5–100; outside **rejected** |

A Guardrail lock on a root field also binds the cloud fields it maps to (`locked: {fifo: false}`
rejects `aws.fifoQueue: true`), and a lock on a cloud field rejects a root value that maps to
something else.

## `spec.aws`

Every input of `terraform-aws-modules/sqs/aws@5.2.2`, camelCased, with the module's types and
nesting. Module defaults apply when a field is unset; a Guardrail `defaults` or `locked` value
takes precedence over them. These rules follow the module:

- `kmsMasterKeyId` set → `sqsManagedSseEnabled` is not sent (the key wins); same for the dead-letter queue.
- The dead-letter queue takes each `dlq<Field>` if set, else the queue's `<field>`, and is FIFO when the queue is.
- `redrivePolicy` / `redriveAllowPolicy` without `createDlq` apply to the queue as given (JSON keys as SQS
  spells them: `deadLetterTargetArn`, `maxReceiveCount`, `redrivePermission`, `sourceQueueArns`). With `createDlq`,
  `redrivePolicy` is merged over `{deadLetterTargetArn: <dlq>, maxReceiveCount: 5}` and `dlqRedriveAllowPolicy`
  over `{redrivePermission: byQueue, sourceQueueArns: [<queue>]}`.
- Queue policies (`createQueuePolicy` / `createDlqQueuePolicy`) are built like `aws_iam_policy_document`:
  statements of the `source…Documents`, then `queuePolicyStatements` (a statement without `resources` gets the
  queue's ARN), then the `override…Documents`; a later statement replaces an earlier one with the same `Sid`.

| Field | Type | Module default | Module variable | Description |
|-------|------|----------------|-----------------|-------------|
| `contentBasedDeduplication` | boolean | — | `content_based_deduplication` | Enables content-based deduplication for FIFO queues |
| `createDlq` | boolean | `false` | `create_dlq` | Determines whether to create SQS dead letter queue |
| `createDlqQueuePolicy` | boolean | `false` | `create_dlq_queue_policy` | Whether to create SQS queue policy |
| `createDlqRedriveAllowPolicy` | boolean | `true` | `create_dlq_redrive_allow_policy` | Determines whether to create a redrive allow policy for the dead letter queue |
| `createQueuePolicy` | boolean | `false` | `create_queue_policy` | Whether to create SQS queue policy |
| `deduplicationScope` | string | — | `deduplication_scope` | Specifies whether message deduplication occurs at the message group or queue level |
| `delaySeconds` | number | — | `delay_seconds` | The time in seconds that the delivery of all messages in the queue will be delayed. An integer from 0 to 900 (15 minutes) |
| `dlqContentBasedDeduplication` | boolean | — | `dlq_content_based_deduplication` | Enables content-based deduplication for FIFO queues |
| `dlqDeduplicationScope` | string | — | `dlq_deduplication_scope` | Specifies whether message deduplication occurs at the message group or queue level |
| `dlqDelaySeconds` | number | — | `dlq_delay_seconds` | The time in seconds that the delivery of all messages in the queue will be delayed. An integer from 0 to 900 (15 minutes) |
| `dlqFifoThroughputLimit` | string | — | `dlq_fifo_throughput_limit` | Specifies whether the Dead Letter Queue FIFO queue throughput quota applies to the entire queue or per message group |
| `dlqKmsDataKeyReusePeriodSeconds` | number | — | `dlq_kms_data_key_reuse_period_seconds` | The length of time, in seconds, for which Amazon SQS can reuse a data key to encrypt or decrypt messages before calling AWS KMS again. An integer representing seconds, between 60 seconds (1 minute) and 86,400 seconds (24 hours) |
| `dlqKmsMasterKeyId` | string | — | `dlq_kms_master_key_id` | The ID of an AWS-managed customer master key (CMK) for Amazon SQS or a custom CMK |
| `dlqMessageRetentionSeconds` | number | — | `dlq_message_retention_seconds` | The number of seconds Amazon SQS retains a message. Integer representing seconds, from 60 (1 minute) to 1209600 (14 days) |
| `dlqName` | string | — | `dlq_name` | This is the human-readable name of the queue. If omitted, Terraform will assign a random name |
| `dlqQueuePolicyStatements` | map | — | `dlq_queue_policy_statements` | A map of IAM policy [statements](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/data-sources/iam_policy_document#statement) for custom permission usage |
| `dlqReceiveWaitTimeSeconds` | number | — | `dlq_receive_wait_time_seconds` | The time for which a ReceiveMessage call will wait for a message to arrive (long polling) before returning. An integer from 0 to 20 (seconds) |
| `dlqRedriveAllowPolicy` | any | — | `dlq_redrive_allow_policy` | The JSON policy to set up the Dead Letter Queue redrive permission, see AWS docs |
| `dlqSqsManagedSseEnabled` | boolean | `true` | `dlq_sqs_managed_sse_enabled` | Boolean to enable server-side encryption (SSE) of message content with SQS-owned encryption keys |
| `dlqTags` | map | — | `dlq_tags` | A mapping of additional tags to assign to the dead letter queue |
| `dlqVisibilityTimeoutSeconds` | number | — | `dlq_visibility_timeout_seconds` | The visibility timeout for the queue. An integer from 0 to 43200 (12 hours) |
| `fifoQueue` | boolean | `false` | `fifo_queue` | Boolean designating a FIFO queue |
| `fifoThroughputLimit` | string | — | `fifo_throughput_limit` | Specifies whether the FIFO queue throughput quota applies to the entire queue or per message group |
| `kmsDataKeyReusePeriodSeconds` | number | — | `kms_data_key_reuse_period_seconds` | The length of time, in seconds, for which Amazon SQS can reuse a data key to encrypt or decrypt messages before calling AWS KMS again. An integer representing seconds, between 60 seconds (1 minute) and 86,400 seconds (24 hours) |
| `kmsMasterKeyId` | string | — | `kms_master_key_id` | The ID of an AWS-managed customer master key (CMK) for Amazon SQS or a custom CMK |
| `maxMessageSize` | number | — | `max_message_size` | The limit of how many bytes a message can contain before Amazon SQS rejects it. An integer from 1024 bytes (1 KiB) up to 1048576 bytes (1024 KiB). The default for this attribute is 262144 (256 KiB) |
| `messageRetentionSeconds` | number | — | `message_retention_seconds` | The number of seconds Amazon SQS retains a message. Integer representing seconds, from 60 (1 minute) to 1209600 (14 days) |
| `overrideDlqQueuePolicyDocuments` | []string | — | `override_dlq_queue_policy_documents` | List of IAM policy documents that are merged together into the exported document. In merging, statements with non-blank `sid`s will override statements with the same `sid` |
| `overrideQueuePolicyDocuments` | []string | — | `override_queue_policy_documents` | List of IAM policy documents that are merged together into the exported document. In merging, statements with non-blank `sid`s will override statements with the same `sid` |
| `queuePolicyStatements` | map | — | `queue_policy_statements` | A map of IAM policy [statements](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/data-sources/iam_policy_document#statement) for custom permission usage |
| `receiveWaitTimeSeconds` | number | — | `receive_wait_time_seconds` | The time for which a ReceiveMessage call will wait for a message to arrive (long polling) before returning. An integer from 0 to 20 (seconds) |
| `redriveAllowPolicy` | any | — | `redrive_allow_policy` | The JSON policy to set up the Dead Letter Queue redrive permission, see AWS docs |
| `redrivePolicy` | any | — | `redrive_policy` | The JSON policy to set up the Dead Letter Queue, see AWS docs. Note: when specifying maxReceiveCount, you must specify it as an integer (5), and not a string ("5") |
| `region` | string | — | `region` | Region of the queue. Region where the resource(s) will be managed. Defaults to the Region set in the provider configuration |
| `sourceDlqQueuePolicyDocuments` | []string | — | `source_dlq_queue_policy_documents` | List of IAM policy documents that are merged together into the exported document. Statements must have unique `sid`s |
| `sourceQueuePolicyDocuments` | []string | — | `source_queue_policy_documents` | List of IAM policy documents that are merged together into the exported document. Statements must have unique `sid`s |
| `sqsManagedSseEnabled` | boolean | `true` | `sqs_managed_sse_enabled` | Boolean to enable server-side encryption (SSE) of message content with SQS-owned encryption keys |
| `visibilityTimeoutSeconds` | number | — | `visibility_timeout_seconds` | The visibility timeout for the queue. An integer from 0 to 43200 (12 hours) |

Not available: `create`: XR existence controls creation; `name`: spec.name names the queue (".fifo" is appended for FIFO queues); `tags`: spec.tags (org tags added by the platform); `use_name_prefix`: names are fixed: spec.name names the queue.

## `spec.gcp`

Every input of `terraform-google-modules/pubsub/google@8.9.1`, plus two Queue fields:

| Field | Description |
|-------|-------------|
| `subscription` | The default pull subscription `<name>`, the one apps read from. Same fields as a `pullSubscriptions` entry (without `name`). Root fields fill it; a value set here wins. `expirationPolicy` defaults to `""` (never expires): GCP's default deletes a subscription idle for 31 days, with its backlog. |
| `createDeadLetterTopic` | Set by `deadLetterQueue`. Creates topic and pull subscription `<name>-dlq` (both never expire) and makes it the default subscription's dead-letter topic. |

These rules follow the module:

- `ackDeadlineSeconds` defaults to 10 on every subscription; `maxDeliveryAttempts` to 5 when a `deadLetterTopic` is set (push subscriptions: unset).
- A subscription with a `deadLetterTopic` (pull, push, BigQuery) gets the Pub/Sub service agent bound as
  `roles/pubsub.publisher` on that topic and `roles/pubsub.subscriber` on the subscription.
  A pull subscription with `serviceAccount` gets that account as `roles/pubsub.subscriber` and `roles/pubsub.viewer`.
- `grantTokenCreator` (module default **true**), `grantBigqueryProjectRoles` (with BigQuery subscriptions) and
  `grantCloudStorageProjectRoles` (with Cloud Storage subscriptions) bind the Pub/Sub service agent to project-wide
  roles. The agent is `pubsubSvcAccountEmail`, else `service-<number>@gcp-sa-pubsub.iam.gserviceaccount.com` from the
  chart value `gcp.projectNumber`; with neither, such a queue is rejected. The suggested baseline locks all three
  grants to `false`: grant them once per project instead.
- Push subscriptions send `x-goog-version` from the entry, else `v1`. (The module derives it from `minimum_backoff`,
  which looks like a bug; this is the one place we differ.)
- `messageStoragePolicy` takes `allowedPersistenceRegions` (or the module's `allowed_persistence_regions`).

| Field | Type | Module default | Module variable | Description |
|-------|------|----------------|-----------------|-------------|
| `bigquerySubscriptions` | []object | — | `bigquery_subscriptions` | The list of the Bigquery push subscriptions. |
| `cloudStorageSubscriptions` | []object | — | `cloud_storage_subscriptions` | The list of the Cloud Storage push subscriptions. |
| `grantBigqueryProjectRoles` | boolean | `true` | `grant_bigquery_project_roles` | Specify true if you want to add bigquery.metadataViewer and bigquery.dataEditor roles to the default Pub/Sub SA. |
| `grantCloudStorageProjectRoles` | boolean | `true` | `grant_cloud_storage_project_roles` | Specify true if you want to add storage.admin role to the default Pub/Sub SA. |
| `grantTokenCreator` | boolean | `true` | `grant_token_creator` | Specify true if you want to add token creator role to the default Pub/Sub SA. |
| `messageStoragePolicy` | map | — | `message_storage_policy` | A map of storage policies. Default - inherit from organization's Resource Location Restriction policy. |
| `pubsubSvcAccountEmail` | string | — | `pubsub_svc_account_email` | Specific Pub/Sub service agent email. This is useful if you are using non-standard service agents (or a non-default universe domain). Leave empty to use the default Google Cloud Platform service agent. |
| `pullSubscriptions` | []object | — | `pull_subscriptions` | The list of the pull subscriptions. |
| `pushSubscriptions` | []object | — | `push_subscriptions` | The list of the push subscriptions. |
| `schema` | object | — | `schema` | Schema for the topic. |
| `subscriptionLabels` | map | — | `subscription_labels` | A map of labels to assign to every Pub/Sub subscription. |
| `topicKmsKeyName` | string | — | `topic_kms_key_name` | The resource name of the Cloud KMS CryptoKey to be used to protect access to messages published on this topic. |
| `topicLabels` | map | — | `topic_labels` | A map of labels to assign to the Pub/Sub topic. |
| `topicMessageRetentionDuration` | string | — | `topic_message_retention_duration` | The minimum duration in seconds to retain a message after it is published to the topic. |

Not available: `create_subscriptions`: a subscription exists when it is listed; the default pull subscription always exists; `create_topic`: XR existence controls creation: every Queue has its topic; `project_id`: the provider's project (setting gcpProject), like the AWS account; `topic`: spec.name names the topic.

## Examples

### Minimal (AWS)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Queue
metadata:
  name: jobs
  namespace: default
spec:
  name: example-jobs
  provider: aws
  aws:
    region: us-east-1
```

### Full (AWS)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Queue
metadata:
  name: orders
  namespace: default
spec:
  name: example-orders
  provider: aws
  deletionPolicy: Delete
  writeConnectionSecretToRef:
    name: orders-queue            # default: queue-orders
  tags:
    team: orders
  # shared by every cloud: the same spec works with provider: gcp plus a gcp block
  fifo: true                      # SQS FIFO queue example-orders.fifo
  visibilityTimeoutSeconds: 60
  messageRetentionSeconds: 345600 # 4 days
  deadLetterQueue: true           # example-orders-dlq.fifo
  maxReceiveCount: 3
  aws:
    region: us-east-1
    contentBasedDeduplication: true
    deduplicationScope: messageGroup
    fifoThroughputLimit: perMessageGroupId
    receiveWaitTimeSeconds: 20    # long polling
    dlqMessageRetentionSeconds: 1209600
    dlqTags:
      purpose: dead-letters
    createQueuePolicy: true
    queuePolicyStatements:
      sns:
        sid: AllowOrdersTopic
        actions: [sqs:SendMessage]
        principals:
        - type: Service
          identifiers: [sns.amazonaws.com]
        condition:
        - test: ArnEquals
          variable: aws:SourceArn
          values: ["arn:aws:sns:us-east-1:111122223333:orders"]
```

### Minimal (GCP)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Queue
metadata:
  name: jobs
  namespace: default
spec:
  name: example-jobs
  provider: gcp
  gcp:
    grantTokenCreator: false      # module default true needs the Pub/Sub service agent (chart value gcp.projectNumber)
```

### Full (GCP)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Queue
metadata:
  name: orders
  namespace: default
spec:
  name: example-orders
  provider: gcp
  deletionPolicy: Delete
  writeConnectionSecretToRef:
    name: orders-queue            # default: queue-orders
  tags:
    team: orders
  # shared by every cloud: the same spec as the aws example
  fifo: true                      # message ordering + exactly-once delivery on the subscription
  visibilityTimeoutSeconds: 60    # ack deadline
  messageRetentionSeconds: 345600
  deadLetterQueue: true           # topic + pull subscription example-orders-dlq
  maxReceiveCount: 5
  gcp:
    pubsubSvcAccountEmail: service-123456789012@gcp-sa-pubsub.iam.gserviceaccount.com
    grantTokenCreator: false
    topicMessageRetentionDuration: 86400s
    messageStoragePolicy:
      allowedPersistenceRegions: [us-central1]
    subscription:                 # the default pull subscription example-orders
      minimumBackoff: 10s
      maximumBackoff: 600s
      serviceAccount: orders-worker@my-project.iam.gserviceaccount.com
    pushSubscriptions:
    - name: example-orders-audit
      pushEndpoint: https://audit.example.com/pubsub
      oidcServiceAccountEmail: audit-push@my-project.iam.gserviceaccount.com
```

### Baseline Guardrail

The platform team's suggested baseline ([examples/guardrail-baseline.yaml](examples/guardrail-baseline.yaml)).
It is not installed by the chart:

```yaml
# Suggested baseline for Queue. A starting point for the platform team; not installed by the chart.
apiVersion: platform.zcentric.com/v1alpha1
kind: Guardrail
metadata:
  name: queue-baseline
spec:
  target:
    kind: Queue
  locked:
    # customer-managed keys for messages at rest: uncomment with your keys (one region per Guardrail for AWS; scope it
    # with namespaceSelector). Each queue uses its own cloud's entry.
    # encryptionKey:
    #   aws: arn:aws:kms:us-east-1:111122223333:key/1234abcd-12ab-34cd-56ef-1234567890ab
    #   gcp: projects/my-project/locations/global/keyRings/platform/cryptoKeys/queues
    # Or, for every region at once: each queue uses its namespace's KeyLookup named platform-key.
    # encryptionKeyRef: { name: platform-key }
    aws:
      # encrypted at rest with SQS-managed keys when no customer key is set (a key takes precedence)
      sqsManagedSseEnabled: true
      dlqSqsManagedSseEnabled: true
    gcp:
      # project-wide roles for the Pub/Sub service agent: the platform grants them once per project, not per queue
      grantTokenCreator: false
      grantBigqueryProjectRoles: false
      grantCloudStorageProjectRoles: false
  defaults:
    # failed messages go to <name>-dlq after 5 deliveries instead of looping forever
    deadLetterQueue: true
    maxReceiveCount: 5
    aws:
      # the dead-letter queue keeps messages the full 14 days, time to look at them
      dlqMessageRetentionSeconds: 1209600
  forbidden:
    # the dead-letter queue accepts redrives from any queue in the account
    aws.dlqRedriveAllowPolicy.redrivePermission: [allowAll]
    aws.redriveAllowPolicy.redrivePermission: [allowAll]
  deletionPolicy:
    allowed: [Retain, Delete]
    default: Retain
  exceptions: []
```

Under it, the minimal examples pass unchanged: they get a dead-letter queue (`<name>-dlq`, 5 deliveries),
SQS-managed encryption on both AWS queues, and `Retain`. These are rejected:

```yaml
spec:
  aws:
    region: us-east-1
    sqsManagedSseEnabled: false
# GuardrailViolation: spec.aws.sqsManagedSseEnabled is locked to True by Guardrail queue-baseline (got False)
---
spec:
  deletionPolicy: Force
# GuardrailViolation: spec.deletionPolicy 'Force' is not allowed by Guardrail queue-baseline (allowed: Delete, Retain)
---
spec:
  provider: gcp
  gcp:
    grantTokenCreator: true
# GuardrailViolation: spec.gcp.grantTokenCreator is locked to False by Guardrail queue-baseline (got True)
```

A team that wants no dead-letter queue sets `deadLetterQueue: false`: it is a default, not a lock.
With a customer-managed key uncommented, every queue encrypts with it; a queue naming another key is rejected.

### In a Helm chart

```yaml
# templates/queue.yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Queue
metadata:
  name: {{ .Release.Name }}
spec:
  name: {{ .Release.Name }}-{{ .Release.Namespace }}
  provider: {{ .Values.queue.provider | default "aws" }}
  deadLetterQueue: true
  {{- with .Values.queue.aws }}
  aws: {{- toYaml . | nindent 4 }}
  {{- end }}
  {{- with .Values.queue.gcp }}
  gcp: {{- toYaml . | nindent 4 }}
  {{- end }}
---
# in the Deployment
envFrom:
- secretRef:
    name: queue-{{ .Release.Name }}
```

## Connection Secret

`queue-<metadata.name>` (or `spec.writeConnectionSecretToRef.name`), written once the queue exists. No
credentials: apps use their own role / service account, with permission on the queue.

| Key | AWS | GCP |
|-----|-----|-----|
| `QUEUE_NAME` | queue name (with `.fifo`) | topic / subscription name |
| `QUEUE_SEND` | queue URL | topic `projects/<p>/topics/<name>` |
| `QUEUE_RECEIVE` | queue URL | subscription `projects/<p>/subscriptions/<name>` |
| `QUEUE_DLQ_RECEIVE` | dead-letter queue URL (with `deadLetterQueue`) | dead-letter subscription |
| `QUEUE_URL`, `QUEUE_ARN`, `QUEUE_REGION`, `QUEUE_DLQ_URL`, `QUEUE_DLQ_ARN` | yes | — |
| `QUEUE_TOPIC`, `QUEUE_SUBSCRIPTION`, `QUEUE_PROJECT` | — | yes |

Code that sends to `QUEUE_SEND` and receives from `QUEUE_RECEIVE` runs on either cloud with the cloud's SDK.

## Deletion

| `deletionPolicy` | While it exists | When the XR is deleted |
|------------------|-----------------|------------------------|
| `Delete` | — (SQS and Pub/Sub have no deletion protection) | deleted in the cloud, with any messages in it |
| `Retain` (default) | — | **left in the cloud** (queues, topics, subscriptions, IAM bindings) |
| `Force` | — | same as `Delete` (nothing to bypass) |

To delete a `Retain` queue: set `deletionPolicy: Delete`, wait until the XR is `SYNCED=True`, then delete
the XR. With Helm: `helm upgrade` with the new value, then `helm uninstall`. The suggested baseline forbids `Force`.

## Status

| Field | Description |
|-------|-------------|
| `status.message` | Human-readable state / error |
| `status.aws.queueId`, `queueUrl`, `queueArn`, `queueName` | The queue (module outputs) |
| `status.aws.deadLetterQueueId`, `deadLetterQueueUrl`, `deadLetterQueueArn`, `deadLetterQueueName` | The dead-letter queue |
| `status.gcp.topic`, `id`, `uri` | The topic: name, `projects/<p>/topics/<name>`, `pubsub.googleapis.com/<id>` |
| `status.gcp.subscriptionNames`, `subscriptionPaths` | Every subscription (default first) |
| `status.guardrails` | Guardrails applied and exceptions used |
