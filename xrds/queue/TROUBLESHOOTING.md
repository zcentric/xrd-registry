# Queue — Troubleshooting

Commands assume the local cluster; on a real cluster use its context explicitly.

```bash
K="kubectl --context orbstack"
$K get queues -n <ns>
$K describe queue <xr> -n <ns>        # status.message, conditions, events
$K get managed -n <ns>                # composed resources
$K describe <mr-kind> <mr> -n <ns>    # provider error
```

## Common states

| Message / condition | Cause | Fix |
|---------------------|-------|-----|
| `spec.aws is required when provider is aws` | missing cloud block | add `spec.aws` (or `spec.gcp: {}`) |
| `GuardrailViolation: …` | a field is locked to another value, a value is forbidden, or the deletionPolicy isn't allowed | change the XR, or ask the platform team for an exception in the named Guardrail |
| `GuardrailConflict` / `GuardrailInvalid` | two Guardrails disagree / a Guardrail is broken | platform team: `kubectl get guardrails`, read status |
| `InvalidSpec: spec.maxReceiveCount needs spec.deadLetterQueue: true` | a receive count with no dead-letter queue | set `deadLetterQueue: true` (or remove `maxReceiveCount`) |
| `InvalidSpec: spec.visibilityTimeoutSeconds 900: GCP (ack deadline) allows 10-600` (or retention / max delivery) | a root value Pub/Sub can't honour | use a value in range, or set the `gcp.subscription` field yourself |
| `InvalidSpec: spec.encryptionKey.aws: the key is in …, this resource in …` | KMS keys are regional | use a key in the queue's region; platform: scope the Guardrail per region |
| `InvalidSpec: the Pub/Sub service agent needs gcp.pubsubSvcAccountEmail or the registry setting gcpProjectNumber …` | a GCP queue with a project grant (`grantTokenCreator` defaults to true) or a dead-letter topic, and the agent's address unknown | set chart value `gcp.projectNumber`, or `gcp.pubsubSvcAccountEmail`, or turn the grants off |
| `InvalidSpec: spec.name '…': Pub/Sub names start with a letter` | GCP topic names start with a letter | rename (`spec.name` is immutable: a new XR) |
| `InvalidSpec: aws.<field> is not a JSON policy document` | a `source…`/`override…PolicyDocuments` entry isn't JSON | fix the document |
| XR Ready, no `QUEUE_*` Secret yet | the Secret is written once the queue reports its URL / the subscription its id | wait one reconcile; else read the `Queue` / `Subscription` MR's conditions |
| `QueuePolicy` / redrive policies appear one reconcile after the queues | they name the queues' ARNs, known only once SQS created them | normal |

## Changing `fifo`

`fifo` is immutable once set: SQS can't turn a queue into a FIFO queue (the name changes to
`.fifo`) and Pub/Sub can't change message ordering on a subscription. Create a new Queue, move
producers and consumers, then delete the old one. Setting `aws.fifoQueue` or
`gcp.subscription.enableMessageOrdering` directly on a live queue fails in the provider the same
way: read the MR's `Synced` condition.

## Deletion didn't delete

`deletionPolicy: Retain` (the default) leaves resources in the cloud. See USAGE.md "Deletion".

## aws-emulator gaps

- The emulator does not evaluate IAM or queue policies: e2e checks the policy documents are set,
  not that they're enforced.
- Queue URLs and ARNs use the emulator's account `000000000000`.
