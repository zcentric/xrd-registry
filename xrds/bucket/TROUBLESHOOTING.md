# Bucket — Troubleshooting

Commands assume the local cluster; on a real cluster use its context explicitly.

```bash
K="kubectl --context orbstack"
$K get buckets.platform.zcentric.com -n <ns>
$K describe buckets.platform.zcentric.com <xr> -n <ns>   # status.message, conditions, events
$K get managed -n <ns>                                   # composed MRs
$K describe <mr-kind> <mr> -n <ns>                       # provider error from AWS
```

`buckets` alone is ambiguous: the provider's `buckets.s3.aws.m.upbound.io` has the same
short name. Use the full name.

## Connection Secret

No `bucket-<metadata.name>` Secret: it is written once the bucket exists. Check `READY` and
`status.arn`.

## Common states

| Message / condition | Cause | Fix |
|---------------------|-------|-----|
| `spec.aws is required when provider is aws` | missing cloud block | add `spec.aws` |
| `GuardrailViolation: aws.<field> …` | a field is locked to another value, a value is forbidden (e.g. `acl: public-read`), or the deletionPolicy isn't allowed | change the XR, or ask the platform team for an exception in the named Guardrail |
| `GuardrailConflict` / `GuardrailInvalid` | two Guardrails disagree / a Guardrail is broken | platform team: `kubectl get guardrails`, read status |
| `ReservedTag: …` | `spec.tags` sets `managed-by`, `xr-namespace` or `xr-name` | remove those keys |
| `InvalidSpec: … needs the registry AWS account id` | a feature puts the account id in a policy or ARN and the chart value `aws.accountId` is empty | platform team: set `aws.accountId` |
| `InvalidSpec: aws.policy is not valid JSON` / `duplicate statement Sids` | the user `policy` | fix the JSON / rename the `Sid` |
| `InvalidSpec: aws.grant needs aws.owner.id` | grants without the owner canonical id | set `aws.owner.id` |
| `Unready resources: bucket` for long | provider can't create the bucket (name taken globally, bad region) | `describe` the `Bucket` MR |
| sub-resources missing, `ResourcesComposed=False … unknowns` | normal for a few seconds: they wait for the bucket's id | wait; if it persists, the bucket MR isn't creating |
| `InvalidSpec: aws.notification.sqsNotifications: '…' is not an SQS queue ARN` | `queueArn` isn't `arn:aws:sqs:<region>:<account>:<name>` | use the queue's ARN (a registry Queue: `status.aws.queueArn`) |
| `InvalidSpec: aws.notification: directory buckets have no event notifications` | notifications on a directory bucket | remove `aws.notification` |
| no `notification` MR yet | it waits until every target policy (`notification-sqs-*`, `-sns-*`, `-lambda-*`) exists | `describe` those MRs; `AccessDenied` there = the target isn't tagged `managed-by=crossplane` (see IAM.md) |
| `BucketNotification` MR: `Unable to validate the following destination configurations` | S3 can't deliver to a target: its policy doesn't allow this bucket (`create*Policy: false` and the grant is missing, or another policy overwrote it) | allow `s3.amazonaws.com` with `aws:SourceArn` = the bucket in the target's policy |
| events stop arriving after another bucket or the Queue changed its policy | a `QueuePolicy`/`TopicPolicy` replaces the whole policy: two writers overwrite each other | one writer: `createSqsPolicy: false` on the buckets, every bucket allowed in the queue's own policy |
| delete hangs, `BucketNotEmpty` on the MR | `deletionPolicy: Delete` on a bucket with objects | empty it, or switch to `Force` (if a Guardrail allows) |
| `AccessDenied` on a bucket MR (`describe` it) | the provider role lacks `iam/provider-policy.json`, or the bucket is missing the `managed-by=crossplane` tag or ABAC (sub-resources fail until `BucketAbac` is Ready; buckets created before ABAC was added get it on the next reconcile) | apply the policy; `aws s3api get-bucket-abac --bucket <name>`; check the tags |

## Deletion didn't delete

`deletionPolicy: Retain` (the default) leaves the bucket in AWS. See USAGE.md "Deletion".

## aws-emulator gaps

- e2e covers: bucket, public access block, policy (deny-insecure, TLS), versioning,
  ownership controls, encryption, Retain and Force deletion. Other sub-resources
  (replication, inventory, analytics, website, logging, directory buckets) are covered by
  render tests only.
- The emulator does not evaluate bucket policies or IAM: e2e checks the policy document,
  not that plain-HTTP requests are actually denied.
- State is in memory: restarting the `aws-emulator` pod loses every bucket while the MRs
  still say they exist. Re-run `make up` and recreate the XRs.
