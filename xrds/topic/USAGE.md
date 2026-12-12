# Topic — Usage

## Shared fields

| Field | Required | Default | Description |
|-------|----------|---------|-------------|
| `spec.name` | yes | | Names the topic (AWS: `<name>`, or `<name>.fifo` with `aws.fifoTopic`; GCP: the Pub/Sub topic). Lowercase, digits and `-`, 3–63 characters; on GCP it must start with a letter. Immutable. |
| `spec.provider` | yes | | `aws` or `gcp`. Immutable. Needs the matching `spec.aws` / `spec.gcp` block (`spec.gcp` may be `{}`). |
| `spec.encryptionKeyRef.name` | no | — | A [KeyLookup](../keylookup/USAGE.md) in this namespace: its key fills `encryptionKey.<cloud>` (if both are set they must be the same key). Waits, keeping what exists, while the lookup isn't ready. |
| `spec.encryptionKey.aws` / `.gcp` | no | — | Customer-managed key for messages at rest; the topic uses its own cloud's entry. AWS: key or alias ARN in the topic's region → `aws.kmsMasterKeyId`. GCP: `projects/…/locations/<loc>/keyRings/…/cryptoKeys/…` → `gcp.topicKmsKeyName`. A cloud field you set wins. Usually locked by the platform's Guardrail. |
| `spec.tags` | no | `{}` | AWS tags / GCP labels on every taggable resource. The platform sets `managed-by`, `xr-namespace` and `xr-name`; setting them yourself is rejected. |
| `spec.deletionPolicy` | no | Guardrail default, else `Retain` | See [Deletion](#deletion). |
| `spec.writeConnectionSecretToRef.name` | no | `topic-<metadata.name>` | Name of the Secret apps read. See [Connection Secret](#connection-secret). |

A Topic is publish/subscribe fan-out: every subscription gets its own copy of each message. For one app's
work queue use a [Queue](../queue/USAGE.md); to fan a topic out to queues, subscribe them here.

## `spec.aws`

Every input of `terraform-aws-modules/sns/aws@7.2.0`, camelCased, with the module's types and nesting.
Module defaults apply when a field is unset; a Guardrail `defaults` or `locked` value takes precedence
over them. These rules follow the module:

- `fifoTopic: true` → the topic is `<name>.fifo`, `signatureVersion` is not sent; FIFO topics deliver only to FIFO SQS queues.
- `createTopicPolicy` (default `true`) writes the topic policy as `aws_iam_policy_document` does: statements of
  `sourceTopicPolicyDocuments`, then the module's `DefaultStatementID` (with `enableDefaultTopicPolicy`, default
  `true`: the topic's own account may publish, subscribe and manage it), then `topicPolicyStatements` (a statement
  without `resources` gets the topic's ARN), then `overrideTopicPolicyDocuments`; a later statement replaces an
  earlier one with the same `Sid`. With `createTopicPolicy: false`, `topicPolicy` (a JSON document) is set on the topic instead.
- `subscriptions`: one `TopicSubscription` per entry, created once the topic exists. An `sqs` endpoint's queue
  must allow the topic to send to it: on a registry [Queue](../queue/USAGE.md) that is `aws.createQueuePolicy` +
  `aws.queuePolicyStatements` (principal `sns.amazonaws.com`, `aws:SourceArn` = the topic ARN). `http`/`https`/`email`
  subscriptions stay pending until the endpoint confirms (`status.aws.subscriptions.<key>.pendingConfirmation`).
- `<protocol>Feedback` (`application`, `firehose`, `http`, `lambda`, `sqs`): `failureRoleArn`, `successRoleArn`,
  `successSampleRate` → the topic's delivery-status logging.

| Field | Type | Module default | Module variable | Description |
|-------|------|----------------|-----------------|-------------|
| `applicationFeedback` | object | — | `application_feedback` | Map of IAM role ARNs and sample rate for success and failure feedback |
| `archivePolicy` | string | — | `archive_policy` | The message archive policy for FIFO topics |
| `contentBasedDeduplication` | boolean | `false` | `content_based_deduplication` | Boolean indicating whether or not to enable content-based deduplication for FIFO topics |
| `createTopicPolicy` | boolean | `true` | `create_topic_policy` | Determines whether an SNS topic policy is created |
| `deliveryPolicy` | string | — | `delivery_policy` | The SNS delivery policy |
| `displayName` | string | — | `display_name` | The display name for the SNS topic |
| `enableDefaultTopicPolicy` | boolean | `true` | `enable_default_topic_policy` | Specifies whether to enable the default topic policy. Defaults to `true` |
| `fifoThroughputScope` | string | — | `fifo_throughput_scope` | Enables higher throughput for FIFO topics by adjusting the scope of deduplication. This attribute has two possible values, Topic and MessageGroup |
| `fifoTopic` | boolean | `false` | `fifo_topic` | Boolean indicating whether or not to create a FIFO (first-in-first-out) topic |
| `firehoseFeedback` | object | — | `firehose_feedback` | Map of IAM role ARNs and sample rate for success and failure feedback |
| `httpFeedback` | object | — | `http_feedback` | Map of IAM role ARNs and sample rate for success and failure feedback |
| `kmsMasterKeyId` | string | — | `kms_master_key_id` | The ID of an AWS-managed customer master key (CMK) for Amazon SNS or a custom CMK |
| `lambdaFeedback` | object | — | `lambda_feedback` | Map of IAM role ARNs and sample rate for success and failure feedback |
| `maximumMessageSize` | number | — | `maximum_message_size` | The maximum size, in bytes, of a message that can be published to the topic. Valid values are 1024 to 1048576 (1 MiB). The default is 262144 (256 KiB). A topic with a maximum_message_size above 256 KiB must have 100 or fewer subscriptions, and each subscription must be an Amazon SQS, Amazon Data Firehose, or AWS Lambda subscription |
| `overrideTopicPolicyDocuments` | array | — | `override_topic_policy_documents` | List of IAM policy documents that are merged together into the exported document. In merging, statements with non-blank `sid`s will override statements with the same `sid` |
| `region` | string | — | `region` | Region where the resource(s) will be managed. Defaults to the Region set in the provider configuration |
| `signatureVersion` | number | — | `signature_version` | If SignatureVersion should be `1` (`SHA1`) or `2` (`SHA256`). The signature version corresponds to the hashing algorithm used while creating the signature of the notifications, subscription confirmations, or unsubscribe confirmation messages sent by Amazon SNS |
| `sourceTopicPolicyDocuments` | array | — | `source_topic_policy_documents` | List of IAM policy documents that are merged together into the exported document. Statements must have unique `sid`s |
| `sqsFeedback` | object | — | `sqs_feedback` | Map of IAM role ARNs and sample rate for success and failure feedback |
| `subscriptions` | map | — | `subscriptions` | A map of subscription definitions to create |
| `topicPolicy` | string | — | `topic_policy` | An externally created fully-formed AWS policy as JSON |
| `topicPolicyStatements` | map | — | `topic_policy_statements` | A map of IAM policy [statements](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/data-sources/iam_policy_document#statement) for custom permission usage |
| `tracingConfig` | string | — | `tracing_config` | Tracing mode of an Amazon SNS topic. Valid values: `PassThrough`, `Active` |

Not available: `create`: XR existence controls creation; `create_subscription`: a subscription exists when it is listed in aws.subscriptions; `data_protection_policy`: provider-aws-sns v2.10.0 has no TopicDataProtectionPolicy MR and Topic has no such field; `name`: spec.name names the topic (".fifo" is appended for FIFO topics); `tags`: spec.tags (org tags added by the platform); `use_name_prefix`: names are fixed: spec.name names the topic.

## `spec.gcp`

Every input of `terraform-google-modules/pubsub/google@8.9.1`: a Pub/Sub topic and the subscriptions you list
(pull, push, BigQuery, Cloud Storage), the counterpart of SNS subscriptions. Nothing else is created: unlike a
Queue there is no default subscription. These rules follow the module:

- `ackDeadlineSeconds` defaults to 10 on every subscription; `maxDeliveryAttempts` to 5 when a `deadLetterTopic` is set (push subscriptions: unset).
  Subscriptions take GCP's own expiration (deleted after 31 days without subscribers) unless an entry sets `expirationPolicy` (`""` = never).
- A subscription with a `deadLetterTopic` (pull, push, BigQuery) gets the Pub/Sub service agent bound as
  `roles/pubsub.publisher` on that topic and `roles/pubsub.subscriber` on the subscription.
  A pull subscription with `serviceAccount` gets that account as `roles/pubsub.subscriber` and `roles/pubsub.viewer`.
- `grantTokenCreator` (module default **true**), `grantBigqueryProjectRoles` (with BigQuery subscriptions) and
  `grantCloudStorageProjectRoles` (with Cloud Storage subscriptions) bind the Pub/Sub service agent to project-wide
  roles. The agent is `pubsubSvcAccountEmail`, else `service-<number>@gcp-sa-pubsub.iam.gserviceaccount.com` from the
  chart value `gcp.projectNumber`; with neither, such a topic is rejected. The suggested baseline locks all three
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

Not available: `create_subscriptions`: a subscription exists when it is listed; `create_topic`: XR existence controls creation; `project_id`: the provider's project (setting gcpProject), like the AWS account; `topic`: spec.name names the topic.

## Examples

### Minimal (AWS)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Topic
metadata:
  name: events
  namespace: default
spec:
  name: example-events
  provider: aws
  aws:
    region: us-east-1
```

### Full (AWS)

An SQS and an HTTPS subscriber, a publish grant for one role, delivery-status logging for SQS.

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Topic
metadata:
  name: orders
  namespace: default
spec:
  name: example-orders
  provider: aws
  deletionPolicy: Delete
  writeConnectionSecretToRef:
    name: orders-topic            # default: topic-orders
  tags:
    team: orders
  aws:
    region: us-east-1
    displayName: Orders
    kmsMasterKeyId: alias/aws/sns
    signatureVersion: 2
    tracingConfig: Active
    sqsFeedback:
      failureRoleArn: arn:aws:iam::111122223333:role/sns-delivery-status
      successRoleArn: arn:aws:iam::111122223333:role/sns-delivery-status
      successSampleRate: 10
    topicPolicyStatements:
      publish:
        sid: AllowOrdersServicePublish
        actions: [sns:Publish]
        principals:
        - type: AWS
          identifiers: ["arn:aws:iam::111122223333:role/orders-service"]
    subscriptions:
      billing:                    # an SQS queue; its own policy must let this topic send (Queue aws.queuePolicyStatements)
        protocol: sqs
        endpoint: arn:aws:sqs:us-east-1:111122223333:example-billing
        rawMessageDelivery: true
        filterPolicy: '{"type": ["order.paid"]}'
      audit:
        protocol: https
        endpoint: https://audit.example.com/sns
```

### Minimal (GCP)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Topic
metadata:
  name: events
  namespace: default
spec:
  name: example-events
  provider: gcp
  gcp:
    grantTokenCreator: false      # module default true needs the Pub/Sub service agent (chart value gcp.projectNumber)
```

### Full (GCP)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Topic
metadata:
  name: orders
  namespace: default
spec:
  name: example-orders
  provider: gcp
  deletionPolicy: Delete
  writeConnectionSecretToRef:
    name: orders-topic            # default: topic-orders
  tags:
    team: orders
  gcp:
    pubsubSvcAccountEmail: service-123456789012@gcp-sa-pubsub.iam.gserviceaccount.com
    grantTokenCreator: false
    topicMessageRetentionDuration: 86400s
    messageStoragePolicy:
      allowedPersistenceRegions: [us-central1]
    pullSubscriptions:
    - name: example-orders-billing
      filter: attributes.type = "order.paid"
      serviceAccount: billing-worker@my-project.iam.gserviceaccount.com
    pushSubscriptions:
    - name: example-orders-audit
      pushEndpoint: https://audit.example.com/pubsub
      oidcServiceAccountEmail: audit-push@my-project.iam.gserviceaccount.com
```

### Fan out to a registry Queue (AWS)

The queue owns its policy (one writer per queue) and lets only this topic send:

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Queue
metadata: { name: billing, namespace: my-team }
spec:
  name: my-team-billing
  provider: aws
  aws:
    region: us-east-1
    createQueuePolicy: true
    queuePolicyStatements:
      orders:
        actions: [sqs:SendMessage]
        principals: [{ type: Service, identifiers: [sns.amazonaws.com] }]
        condition:
        - { test: ArnEquals, variable: aws:SourceArn, values: ["arn:aws:sns:us-east-1:111122223333:my-team-orders"] }
---
apiVersion: platform.zcentric.com/v1alpha1
kind: Topic
metadata: { name: orders, namespace: my-team }
spec:
  name: my-team-orders
  provider: aws
  aws:
    region: us-east-1
    subscriptions:
      billing:
        protocol: sqs
        endpoint: arn:aws:sqs:us-east-1:111122223333:my-team-billing
        rawMessageDelivery: true     # the queue gets the message itself, not the SNS envelope
```

### Baseline Guardrail

Suggested for the platform team in [examples/guardrail-baseline.yaml](examples/guardrail-baseline.yaml) (not installed):

```yaml
# Suggested baseline for Topic. A starting point for the platform team; not installed by the chart.
apiVersion: platform.zcentric.com/v1alpha1
kind: Guardrail
metadata:
  name: topic-baseline
spec:
  target:
    kind: Topic
  locked:
    # customer-managed keys for messages at rest: uncomment with your keys (one region per Guardrail for AWS; scope it
    # with namespaceSelector). Each topic uses its own cloud's entry.
    # encryptionKey:
    #   aws: arn:aws:kms:us-east-1:111122223333:key/1234abcd-12ab-34cd-56ef-1234567890ab
    #   gcp: projects/my-project/locations/global/keyRings/platform/cryptoKeys/topics
    # Or, for every region at once: each topic uses its namespace's KeyLookup named platform-key.
    # encryptionKeyRef: { name: platform-key }
    aws:
      # subscribers verify message signatures with SHA256, not SHA1 (ignored for FIFO topics)
      signatureVersion: 2
    gcp:
      # project-wide roles for the Pub/Sub service agent: the platform grants them once per project, not per topic
      grantTokenCreator: false
      grantBigqueryProjectRoles: false
      grantCloudStorageProjectRoles: false
  defaults:
    aws:
      # SNS stores messages unencrypted unless a key is set: use the AWS-managed key when no customer key is given
      kmsMasterKeyId: alias/aws/sns
  forbidden: {}
  deletionPolicy:
    allowed: [Retain, Delete]
    default: Retain
  exceptions: []
```

With it, a topic that sets nothing gets the AWS-managed key `alias/aws/sns` (a customer key from `encryptionKey`
or `aws.kmsMasterKeyId` wins), SHA256 message signatures, and `Retain`. These are rejected:

```yaml
spec:
  aws:
    region: us-east-1
    signatureVersion: 1
# GuardrailViolation: spec.aws.signatureVersion is locked to 2 by Guardrail topic-baseline (got 1)
---
spec:
  deletionPolicy: Force
# GuardrailViolation: spec.deletionPolicy 'Force' is not allowed by Guardrail topic-baseline (allowed: Delete, Retain)
---
spec:
  provider: gcp
  gcp:
    grantTokenCreator: true
# GuardrailViolation: spec.gcp.grantTokenCreator is locked to False by Guardrail topic-baseline (got True)
```

### In a Helm chart

```yaml
# templates/topic.yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Topic
metadata:
  name: {{ .Release.Name }}
spec:
  name: {{ .Release.Name }}-{{ .Release.Namespace }}
  provider: {{ .Values.topic.provider | default "aws" }}
  {{- with .Values.topic.aws }}
  aws: {{- toYaml . | nindent 4 }}
  {{- end }}
  {{- with .Values.topic.gcp }}
  gcp: {{- toYaml . | nindent 4 }}
  {{- end }}
---
# in the Deployment
envFrom:
- secretRef:
    name: topic-{{ .Release.Name }}
```

## Connection Secret

`topic-<metadata.name>` (or `spec.writeConnectionSecretToRef.name`), written once the topic exists. No
credentials: apps use their own role / service account, with permission to publish.

| Key | AWS | GCP |
|-----|-----|-----|
| `TOPIC_NAME` | topic name (with `.fifo`) | topic name |
| `TOPIC_PUBLISH` | topic ARN | topic `projects/<p>/topics/<name>` |
| `TOPIC_ARN`, `TOPIC_REGION` | yes | — |
| `TOPIC_ID`, `TOPIC_PROJECT` | — | yes |

Code that publishes to `TOPIC_PUBLISH` runs on either cloud with the cloud's SDK. Subscribers read their own
resource (a Queue's Secret, a push endpoint).

## Deletion

| `deletionPolicy` | While it exists | When the XR is deleted |
|------------------|-----------------|------------------------|
| `Delete` | — (SNS and Pub/Sub have no deletion protection) | deleted in the cloud, with its subscriptions |
| `Retain` (default) | — | **left in the cloud** (topic, policy, subscriptions, IAM bindings) |
| `Force` | — | same as `Delete` (nothing to bypass) |

To delete a `Retain` topic: set `deletionPolicy: Delete`, wait until the XR is `SYNCED=True`, then delete
the XR. With Helm: `helm upgrade` with the new value, then `helm uninstall`. The suggested baseline forbids `Force`.

## Status

| Field | Description |
|-------|-------------|
| `status.message` | Human-readable state / error |
| `status.aws.topicArn`, `topicId`, `topicName`, `topicOwner`, `topicBeginningArchiveTime` | The topic (module outputs) |
| `status.aws.subscriptions.<key>.arn`, `.pendingConfirmation` | Each subscription |
| `status.gcp.topic`, `id`, `uri` | The topic: name, `projects/<p>/topics/<name>`, `pubsub.googleapis.com/<id>` |
| `status.gcp.subscriptionNames`, `subscriptionPaths` | Every subscription |
| `status.guardrails` | Guardrails applied and exceptions used |
