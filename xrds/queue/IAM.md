# Queue — IAM

## AWS

Crossplane acts in the AWS account it runs in via `ClusterProviderConfig/default`
(IRSA / EKS Pod Identity on the provider pods).

## Provider policy: [iam/provider-policy.json](iam/provider-policy.json)

Changes and deletes only queues tagged `managed-by=crossplane` (AGENTS.md "Provider IAM"). SQS
evaluates `aws:RequestTag` on `CreateQueue`/`TagQueue` and `aws:ResourceTag` on the other queue
actions, so every grant that changes AWS is scoped.

| Statement | Allows | Scoped by |
|-----------|--------|-----------|
| `Read` | `sqs:GetQueueAttributes`, `GetQueueUrl`, `ListQueueTags`, `ListQueues` | — (reads only) |
| `QueueCreateOnlyTagged` | `sqs:CreateQueue`, `sqs:TagQueue` | request carries `managed-by=crossplane` |
| `QueueManageOnlyTagged` | `sqs:SetQueueAttributes` (attributes, redrive and queue policies), `DeleteQueue`, `TagQueue`, `UntagQueue` | queue's `managed-by=crossplane` tag |
| `KeepManagedByTag` (Deny) | removing the `managed-by` tag | — |
| `NoOtherManagedByValue` (Deny) | creating or tagging with `managed-by` other than `crossplane` | — |
| `NoClaimingOthers` (Deny) | tagging a queue whose `managed-by` is another value | — |

### Limits

- Like ElastiCache and S3, a queue with **no** `managed-by` tag can be claimed: `TagQueue` with
  `managed-by=crossplane` passes `QueueCreateOnlyTagged`. An SCP that denies `sqs:TagQueue` with
  `aws:RequestTag/managed-by` to every principal but Crossplane's closes that.
- The provider needs no KMS permission: SQS uses `kmsMasterKeyId` only when messages are sent
  and received. Producers and consumers need `kms:GenerateDataKey` / `kms:Decrypt` on the key, in
  their own roles. For a key shared with AWS services (SNS, EventBridge publishing to the queue),
  the key policy must allow them too.

## GCP

Crossplane works in the GCP project of `ClusterProviderConfig/default`. Give its service account, in
that project:

| Role | For |
|------|-----|
| `roles/pubsub.admin` | topics, subscriptions, schemas, and the topic / subscription IAM bindings for dead-letter topics and `serviceAccount`s |
| `roles/resourcemanager.projectIamAdmin` | only if the module's project grants are used (`grantTokenCreator`, `grantBigqueryProjectRoles`, `grantCloudStorageProjectRoles`). The suggested baseline locks them off; then grant the Pub/Sub service agent those roles once yourself and leave this role out |

### Limits

- **No equivalent of the AWS `managed-by` scoping.** GCP IAM conditions can match resource names
  and Resource Manager *tags*, not *labels*. To limit what the provider can touch, give Crossplane
  its own project, or an IAM condition on a topic/subscription name prefix if your queue names share one.
- `roles/resourcemanager.projectIamAdmin` lets the provider grant any role in the project. Avoid it
  (lock the three grants to `false`) unless you need per-queue grants.
- Not checked against real GCP: there is no GCP emulator. GCP is covered by render tests only.

## Apps

The connection Secret holds no credentials. An app needs, in its own role / service account:
AWS `sqs:SendMessage`, `sqs:ReceiveMessage`, `sqs:DeleteMessage`, `sqs:ChangeMessageVisibility`
(and the KMS actions above with a customer key); GCP `roles/pubsub.publisher` on the topic and
`roles/pubsub.subscriber` on the subscription (`gcp.subscription.serviceAccount` grants the latter).

## Function permissions

None: the function makes no cloud calls for Queue.
