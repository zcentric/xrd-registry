# Topic — IAM

## AWS

Crossplane acts in the AWS account it runs in via `ClusterProviderConfig/default`
(IRSA / EKS Pod Identity on the provider pods).

## Provider policy: [iam/provider-policy.json](iam/provider-policy.json)

Changes and deletes only topics tagged `managed-by=crossplane` (AGENTS.md "Provider IAM"). SNS
evaluates `aws:RequestTag` on `CreateTopic`/`TagResource` and `aws:ResourceTag` on the topic
actions. Subscriptions can't be tagged: creating one is scoped by its topic (`sns:Subscribe`),
changing or removing one is not.

| Statement | Allows | Scoped by |
|-----------|--------|-----------|
| `Read` | `sns:GetTopicAttributes`, `GetSubscriptionAttributes`, `ListSubscriptionsByTopic`, `ListTagsForResource`, `ListTopics` | — (reads only) |
| `TopicCreateOnlyTagged` | `sns:CreateTopic`, `sns:TagResource` | request carries `managed-by=crossplane` |
| `TopicManageOnlyTagged` | `sns:SetTopicAttributes` (attributes and the topic policy), `DeleteTopic`, `Subscribe`, `TagResource`, `UntagResource` | topic's `managed-by=crossplane` tag |
| `SubscriptionsUntaggable` | `sns:SetSubscriptionAttributes`, `sns:Unsubscribe` | — (subscriptions have no tags) |
| `KeepManagedByTag` (Deny) | removing the `managed-by` tag | — |
| `NoOtherManagedByValue` (Deny) | creating or tagging with `managed-by` other than `crossplane` | — |
| `NoClaimingOthers` (Deny) | tagging a topic whose `managed-by` is another value | — |

### Limits

- `SubscriptionsUntaggable` lets the provider change or remove **any** subscription in the account.
  An SCP or permission boundary can't narrow it by tag either; if that matters, give Crossplane its
  own account.
- Like SQS, a topic with **no** `managed-by` tag can be claimed: `TagResource` with
  `managed-by=crossplane` passes `TopicCreateOnlyTagged`. An SCP that denies `sns:TagResource` with
  `aws:RequestTag/managed-by` to every principal but Crossplane's closes that.
- The provider needs no KMS permission: SNS uses `kmsMasterKeyId` when messages are published.
  Publishers need `kms:GenerateDataKey` / `kms:Decrypt` on a customer key. An SQS subscriber encrypted
  with the AWS-managed `alias/aws/sqs` key can't receive from SNS (SNS can't use that key): use SQS-managed
  encryption (the Queue baseline) or a customer key whose policy allows `sns.amazonaws.com`.
- Feedback roles (`aws.<protocol>Feedback`) are only named: SNS assumes them; the provider doesn't
  need `iam:PassRole` for them.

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
  its own project, or an IAM condition on a topic/subscription name prefix.
- Not checked against real GCP: there is no GCP emulator. GCP is covered by render tests only.

## Apps

The connection Secret holds no credentials. A publisher needs, in its own role / service account:
AWS `sns:Publish` on the topic (and the KMS actions above with a customer key); GCP
`roles/pubsub.publisher` on the topic. Subscribers need what their own resource needs (a Queue's
receive permissions, a push endpoint's OIDC audience check).

## Function permissions

None: the function makes no cloud calls for Topic.
