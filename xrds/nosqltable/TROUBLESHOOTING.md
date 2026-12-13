# NoSqlTable — Troubleshooting

Commands assume the local cluster; on a real cluster use its context explicitly.

```bash
K="kubectl --context orbstack"
$K get nosqltables.platform.zcentric.com -n <ns>
$K describe nosqltables.platform.zcentric.com <xr> -n <ns>   # status.message, conditions, events
$K get managed -n <ns>                                       # composed resources
$K describe <mr-kind> <mr> -n <ns>                           # provider error
```

`table` is also the short name of the providers' `Table` MRs: use the full name
`nosqltables.platform.zcentric.com` for the XR.

## Common states

| Message / condition | Cause | Fix |
|---------------------|-------|-----|
| `spec.aws is required when provider is aws` | missing cloud block | add `spec.aws` (with `region`) or `spec.gcp` (with `location`) |
| `streamViewType is required when streamEnabled is true` | DynamoDB needs a view type for a stream | set `aws.streamViewType` |
| `GuardrailViolation: …` | a field is locked to another value, a value is forbidden, or the deletionPolicy isn't allowed | change the XR, or ask the platform team for an exception in the named Guardrail |
| `GuardrailViolation: spec.aws.pointInTimeRecoveryEnabled is …, but spec.pointInTimeRecovery is locked …` | the cloud field contradicts a locked root field | drop the cloud field |
| `GuardrailConflict` / `GuardrailInvalid` | two Guardrails disagree / a Guardrail is broken | platform team: `kubectl get guardrails`, read status |
| `InvalidSpec: spec.aws.deletionProtectionEnabled … contradicts deletionPolicy …` (or `gcp.deleteProtectionState`) | protection follows `deletionPolicy` | drop the field, or change `deletionPolicy` |
| `InvalidSpec: spec.encryptionKey.aws: the key is in …, this resource in …` | KMS keys are regional | use a key in the table's region; platform: scope the Guardrail per region |
| `InvalidSpec: spec.encryptionKey.aws: use the key ARN, not an alias` | DynamoDB reports the key ARN, an alias would never converge | use the key ARN |
| `InvalidSpec: spec.encryptionKey.gcp: the key is in us-east1, this resource in us` | Firestore multi-regions take keys from the KMS multi-region (`nam5`/`nam7` → `us`, `eur3` → `europe`) | use a key in that location |
| `InvalidSpec: spec.aws.serverSideEncryptionKmsKeyArn needs serverSideEncryptionEnabled: true` | a key with SSE off | remove the key or turn SSE on |
| `InvalidSpec: spec.aws.autoscalingRead needs spec.aws.readCapacity` | the module uses `readCapacity` / `writeCapacity` as the autoscaling minimum | set it (and `billingMode: PROVISIONED`) |
| `InvalidSpec: spec.name '…': a Firestore database id is 4-63 characters and starts with a letter` | Firestore id rules | rename (`spec.name` is immutable: a new XR) |
| `ResourcePolicy` / scaling `Target`s / Firestore `Index`/`Field` appear one reconcile after the table | they name the table / database, known only once it exists | normal |
| Table `Synced=False`, `ValidationException` on update | a creation-only setting changed (key schema, LSIs, restore / import source, CMEK on GCP) | create a new XR; DynamoDB can't change these in place |
| Capacity flips back after autoscaling | `autoscalingEnabled: false`, or capacity fields set outside `spec.initProvider` | enable autoscaling; see USAGE.md `spec.aws` (and the LateInitialize note below) |

## Autoscaling and LateInitialize

With `deletionPolicy: Retain` the MR's `managementPolicies` include `LateInitialize`. If the provider late-initialises
the table's `readCapacity`/`writeCapacity` into `spec.forProvider`, it would push them back after the autoscaler
changed them. Check `$K get table.dynamodb.aws.m.upbound.io <mr> -n <ns> -o yaml` for `forProvider.readCapacity`
when autoscaling misbehaves.

## Firestore database ids

A deleted Firestore database id can't be reused for some time; a new XR with the same `spec.name` fails until then.

## Deletion didn't delete

`deletionPolicy: Retain` (the default) leaves resources in the cloud with deletion protection on. See USAGE.md
"Deletion".

## aws-emulator gaps

aws-emulator documents DynamoDB, so tables, TTL, streams and point-in-time recovery are expected to work; it keeps no
separate state per region, so global-table replicas and cross-region restores are not tested. It does not evaluate
IAM or resource policies: e2e asserts the tags and settings, not enforcement.
