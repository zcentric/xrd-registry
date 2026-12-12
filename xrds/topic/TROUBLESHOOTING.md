# Topic — Troubleshooting

Commands assume the local cluster; on a real cluster use its context explicitly.

```bash
K="kubectl --context orbstack"
$K get topics.platform.zcentric.com -n <ns>
$K describe topics.platform.zcentric.com <xr> -n <ns>   # status.message, conditions, events
$K get managed -n <ns>                                  # composed resources
$K describe <mr-kind> <mr> -n <ns>                      # provider error
```

`topic` is also the short name of the providers' `Topic` MRs: use the full name
`topics.platform.zcentric.com` for the XR.

## Common states

| Message / condition | Cause | Fix |
|---------------------|-------|-----|
| `spec.aws is required when provider is aws` | missing cloud block | add `spec.aws` (or `spec.gcp: {}`) |
| `GuardrailViolation: …` | a field is locked to another value, a value is forbidden, or the deletionPolicy isn't allowed | change the XR, or ask the platform team for an exception in the named Guardrail |
| `GuardrailConflict` / `GuardrailInvalid` | two Guardrails disagree / a Guardrail is broken | platform team: `kubectl get guardrails`, read status |
| `InvalidSpec: spec.encryptionKey.aws: the key is in …, this resource in …` | KMS keys are regional | use a key in the topic's region; platform: scope the Guardrail per region |
| `InvalidSpec: the Pub/Sub service agent needs gcp.pubsubSvcAccountEmail or the registry setting gcpProjectNumber …` | a GCP topic with a project grant (`grantTokenCreator` defaults to true) or a subscription with a dead-letter topic, and the agent's address unknown | set chart value `gcp.projectNumber`, or `gcp.pubsubSvcAccountEmail`, or turn the grants off |
| `InvalidSpec: spec.name '…': Pub/Sub names start with a letter` | GCP topic names start with a letter | rename (`spec.name` is immutable: a new XR) |
| `InvalidSpec: aws.<field> is not a JSON policy document` | a `source…`/`override…TopicPolicyDocuments` entry isn't JSON | fix the document |
| `TopicPolicy` / `TopicSubscription`s appear one reconcile after the topic | they name the topic's ARN, known only once SNS created it | normal |
| `status.aws.subscriptions.<key>.pendingConfirmation: true` | `http`/`https`/`email` endpoints must confirm the subscription | confirm from the endpoint (SNS sends a `SubscriptionConfirmation` message) |
| An SQS subscriber gets nothing | the queue's policy doesn't let the topic send, or a FIFO topic → standard queue, or a queue encrypted with `alias/aws/sqs`, which SNS can't use | Queue `aws.queuePolicyStatements` allowing `sns.amazonaws.com` with `aws:SourceArn` = the topic ARN (USAGE.md); FIFO to FIFO; SQS-managed encryption or a customer key whose policy allows SNS |

## Changing `aws.fifoTopic`

SNS can't turn a topic into a FIFO topic (the name changes to `.fifo`): the schema rejects the
change. Create a new Topic, move publishers and subscribers, then delete the old one.

## Deletion didn't delete

`deletionPolicy: Retain` (the default) leaves resources in the cloud. See USAGE.md "Deletion".

## aws-emulator gaps

- The emulator does not evaluate IAM or topic policies: e2e checks the policy document is set, not
  that it's enforced. It does check a queue's policy before delivering SNS messages to it.
- Topic ARNs use the emulator's account `000000000000`.
