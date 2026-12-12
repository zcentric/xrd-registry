# Queue

A message queue for one app's work: Amazon SQS on AWS, Pub/Sub on GCP. App teams give a name
and a cloud; the composition builds the queue, an optional dead-letter queue, policies and IAM
bindings, and writes a Secret with where to send and where to receive.

Pub/Sub has no plain queue, so on GCP a Queue is a **topic plus a default pull subscription**
with the same name: apps publish to the topic and pull from the subscription. The settings that
mean the same on both clouds sit at the root of the spec (`fifo`, `visibilityTimeoutSeconds`,
`messageRetentionSeconds`, `deadLetterQueue`, `maxReceiveCount`, `encryptionKey`) and are mapped
to SQS attributes or to that subscription. The cloud block (`aws:`, `gcp:`) holds every input of
the reference module, and a field set there wins over the root field it maps from.

## Minimal example

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Queue
metadata: { name: jobs, namespace: my-team }
spec:
  name: my-team-jobs
  provider: aws
  deadLetterQueue: true
  aws:
    region: us-east-1
```

Apps read `QUEUE_SEND` / `QUEUE_RECEIVE` from the Secret `queue-jobs` (see USAGE.md).

## What gets created

| Cloud | Resources |
|-------|-----------|
| aws | `Queue` (SQS; `<name>` or `<name>.fifo`), with `deadLetterQueue` a second `Queue` `<name>-dlq` + `QueueRedrivePolicy` + `QueueRedriveAllowPolicy`; `QueuePolicy` per queue when asked (`aws.createQueuePolicy`) |
| gcp | `Topic` + `Subscription` `<name>` (pull, never expires); with `deadLetterQueue` a `<name>-dlq` topic and subscription and the Pub/Sub service agent's `TopicIAMMember` / `SubscriptionIAMMember`; push, BigQuery and Cloud Storage subscriptions, `Schema`, and project-wide `ProjectIAMMember` grants when asked |

Modelled on `terraform-aws-modules/sqs/aws@5.2.2` and `terraform-google-modules/pubsub/google@8.9.1`
(see [reference.yaml](reference.yaml)). AWS uses `provider-aws-sqs`; GCP uses `provider-gcp-pubsub`
and, for project grants, `provider-gcp-cloudplatform`.

## Guardrails

The platform team decides policy by deploying `Guardrail` resources (see the root README). A
suggested baseline is in [examples/guardrail-baseline.yaml](examples/guardrail-baseline.yaml), not
installed by default. In plain words it: gives every queue a dead-letter queue after 5 deliveries
(a default teams can turn off), keeps AWS queues encrypted at rest, stops a dead-letter queue
accepting redrives from any queue, keeps project-wide Pub/Sub grants out of app XRs, and allows only
`Retain` or `Delete`. A customer-managed key can be locked in it (commented out). USAGE.md quotes it
with examples.

## Dependencies

None. Optional: a [KeyLookup](../keylookup/README.md) via `spec.encryptionKeyRef` for a customer-managed key.

See [USAGE.md](USAGE.md), [IAM.md](IAM.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
