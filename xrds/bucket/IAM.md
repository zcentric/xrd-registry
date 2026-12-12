# Bucket — IAM

Crossplane works in the AWS account it runs in, through `ClusterProviderConfig/default`
(IRSA or EKS Pod Identity on the provider pods). The function needs no AWS access for
buckets.

## Provider policy: [iam/provider-policy.json](iam/provider-policy.json)

The policy lets the provider **change or delete only buckets tagged
`managed-by=crossplane`**. Every bucket this XRD creates carries that tag; consumers cannot
set or remove it (it is a platform tag, see AGENTS.md). Buckets made any other way are
read-only to Crossplane.

| Statement | Allows | Scoped by |
|-----------|--------|-----------|
| `ReadBucketSettings` | read bucket configuration (`s3:GetBucket*`, `s3:Get*Configuration`, tags) | — (reads only; no object reads) |
| `CreateOnlyTagged` | `CreateBucket` and tag-on-create | the request must carry `managed-by=crossplane` |
| `EnableAbac` | `PutBucketAbac` | — (see below) |
| `ManageOnlyTagged` | every setting, tag updates, delete, and the object listing/deletes `Force` needs | the bucket's `managed-by=crossplane` tag |
| `NotificationTargetsRead` | read the targets' policies (`sqs:GetQueueAttributes`, `sns:GetTopicAttributes`, `lambda:GetPolicy`) | — (reads only) |
| `NotificationTargetPoliciesOnlyTagged` | write the delivery policy on a notification target (`sqs:SetQueueAttributes`, `sns:SetTopicAttributes`, `lambda:AddPermission` / `RemovePermission`) | the target's `managed-by=crossplane` tag: a queue, topic or function Crossplane doesn't manage is denied (set `createSqsPolicy` / `createSnsPolicy` / `createLambdaPermission: false` and grant delivery in its own policy) |
| `PassReplicationRole` | `iam:PassRole` to S3 for `replicationConfiguration.role` | `iam:PassedToService` |
| `KeepManagedByTag`, `NoOtherManagedByValue`, `NoClaimingOthers` (Deny) | — | `managed-by` can't be removed or changed to another value, and buckets tagged `managed-by=<something else>` can't be retagged |

### Why every bucket gets `BucketAbac`

S3 general-purpose buckets ignore tag conditions (`aws:ResourceTag`) until ABAC is turned on
for that bucket. The composition therefore creates a `BucketAbac` (status `Enabled`) for
every general-purpose bucket, and every other setting waits until it exists. Directory
buckets always evaluate tags, so they need none. With ABAC on, S3 manages tags through
`TagResource`/`UntagResource`; `PutBucketTagging` stops working. The provider already uses
the new calls.

`PutBucketAbac` itself cannot be scoped by tag, because the tag is not evaluated until ABAC
is on. The role can therefore turn ABAC on for any bucket. That changes nothing unless
another policy uses tag conditions on that bucket.

### Limits

- This is defence against mistakes and a narrower blast radius, not a hard boundary against
  a compromised provider. A compromised provider can still tag an *untagged* bucket
  `managed-by=crossplane`, turn ABAC on, and then manage it. Two mitigations:
  - tag buckets owned elsewhere `managed-by=<owner>`, which `NoClaimingOthers` protects;
  - add an SCP that denies `s3:TagResource` with `aws:RequestTag/managed-by` to everyone
    but the provider role, outside `CreateBucket`.
- `ReadBucketSettings` can read any bucket's configuration (policy, ACL, settings), not its
  objects.
- Not checked against real AWS: aws-emulator does not evaluate IAM. `make iam-check` checks
  every action, resource and condition key against AWS's IAM reference
  (`hack/iamcheck.py`). e2e checks that buckets carry the tag and have ABAC on.

## Customer-managed key (`spec.encryptionKey.aws`)

The provider sets the bucket's default encryption; S3 doesn't check the key then, so the
provider needs no KMS permissions. Every principal that writes objects needs
`kms:GenerateDataKey` on the key, and every reader `kms:Decrypt`: grant them in the key policy
(or the apps' roles), scoped to that key. With Bucket Keys on (the baseline's default), S3 calls
KMS far less often, which keeps the key's request quota and cost down.

## Function permissions

None. Bucket is not a data source.
