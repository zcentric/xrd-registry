# Topic

Publish/subscribe fan-out: Amazon SNS on AWS, a Pub/Sub topic on GCP. App teams give a name and
a cloud; the composition builds the topic, its policy and the subscriptions they list, and writes a
Secret with where to publish.

On GCP an SNS topic's counterpart is a **Pub/Sub topic plus the subscriptions you list** (pull,
push, BigQuery, Cloud Storage), both modelled by the same module as [Queue](../queue/README.md)'s GCP
side. A Topic has no subscription of its own: each subscriber gets one. For one app's work queue,
use a Queue; to fan a topic out to queues, subscribe them here.

The settings that mean the same on both clouds sit at the root of the spec (`encryptionKey`,
`encryptionKeyRef`); the cloud block (`aws:`, `gcp:`) holds every input of the reference module, and
a field set there wins over the root field it maps from.

## Minimal example

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Topic
metadata: { name: orders, namespace: my-team }
spec:
  name: my-team-orders
  provider: aws
  aws:
    region: us-east-1
```

Apps publish to `TOPIC_PUBLISH` from the Secret `topic-orders` (see USAGE.md).

## What gets created

| Cloud | Resources |
|-------|-----------|
| aws | `Topic` (SNS; `<name>` or `<name>.fifo`), `TopicPolicy` (module default; `aws.createTopicPolicy`), a `TopicSubscription` per `aws.subscriptions` entry |
| gcp | `Topic`, a `Subscription` per `pullSubscriptions` / `pushSubscriptions` / `bigquerySubscriptions` / `cloudStorageSubscriptions` entry, `Schema` when given, and the module's IAM bindings (`TopicIAMMember` / `SubscriptionIAMMember` for dead-letter topics and subscriber service accounts, project-wide `ProjectIAMMember` grants when asked) |

Modelled on `terraform-aws-modules/sns/aws@7.2.0` and `terraform-google-modules/pubsub/google@8.9.1`
(see [reference.yaml](reference.yaml)). AWS uses `provider-aws-sns`; GCP uses `provider-gcp-pubsub`
and, for project grants, `provider-gcp-cloudplatform`. Not modelled: the module's
`data_protection_policy` (provider-aws-sns has no resource for it).

## Guardrails

The platform team decides policy by deploying `Guardrail` resources (see the root README). A
suggested baseline is in [examples/guardrail-baseline.yaml](examples/guardrail-baseline.yaml), not
installed by default. In plain words it: encrypts SNS topics at rest with the AWS-managed key unless
the team gives its own key, makes SNS sign messages with SHA256, keeps project-wide Pub/Sub grants
out of app XRs, and allows only `Retain` or `Delete`. A customer-managed key can be locked in it
(commented out). USAGE.md quotes it with examples.

## Dependencies

None. Optional: a [KeyLookup](../keylookup/README.md) via `spec.encryptionKeyRef` for a
customer-managed key; [Queue](../queue/README.md)s as SQS subscribers (USAGE.md "Fan out to a
registry Queue").

See [USAGE.md](USAGE.md), [IAM.md](IAM.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
