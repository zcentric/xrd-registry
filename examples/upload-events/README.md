# Example: a bucket that notifies a queue on object changes

How a team builds its own XRD on top of the registry. `UploadBucket` (group `apps.example.com`,
owned by the team, not the registry) composes two registry XRs:

- a `Queue` `<name>-events`, with a dead-letter queue, whose policy lets only this bucket send to it;
- a `Bucket` `<name>` whose `aws.notification` sends object events to that queue.

```
UploadBucket invoices ──▶ Queue invoices  (SQS my-team-invoices-events + -dlq, policy: allow the bucket)
                     └──▶ Bucket invoices (S3 my-team-invoices, events ──▶ the queue)
```

| File | |
|------|-|
| [definition.yaml](definition.yaml) | the team's XRD: `name`, `region`, `events`, `filterPrefix`, `filterSuffix`, `deletionPolicy` |
| [composition.yaml](composition.yaml) | function-pythonic, inline Python (the team can't import the registry's package, and needn't) |
| [xr.yaml](xr.yaml) | an `UploadBucket` |

## Use it

```bash
kubectl apply -f definition.yaml -f composition.yaml   # needs the registry chart (function-pythonic, Bucket, Queue)
kubectl apply -f xr.yaml
kubectl get uploadbucket,bucket,queue -n my-team
```

```yaml
apiVersion: apps.example.com/v1alpha1
kind: UploadBucket
metadata: { name: invoices, namespace: my-team }
spec:
  name: my-team-invoices
  region: us-east-1
  events: ["s3:ObjectCreated:*", "s3:ObjectRemoved:*"]   # default: ["s3:ObjectCreated:*"]
  filterPrefix: incoming/
```

The app reads the registry's Secrets: `bucket-invoices` (`BUCKET_NAME`, …) to upload and
`queue-invoices` (`QUEUE_RECEIVE`, `QUEUE_DLQ_RECEIVE`, …) to consume events. Each message is an S3
event (`Records[].eventName`, `Records[].s3.object.key`); S3 also sends one `s3:TestEvent` when the
notification is first set up.

## How it fits together

1. **One policy writer.** A queue has one policy. The Queue writes it (`aws.createQueuePolicy` with a
   statement allowing `s3.amazonaws.com` from this bucket's ARN), and the Bucket is told not to
   (`notification.createSqsPolicy: false`). If both wrote it they would overwrite each other.
2. **Order.** S3 checks it may deliver when the notification is saved, so the composition adds
   `aws.notification` only once the Queue is Ready (its policy is in place). Once added it stays, so a
   Queue that is briefly not ready doesn't remove the notification.
3. **Wiring.** The bucket's ARN is known from its name (`arn:aws:s3:::<name>`); the queue's ARN and URL
   come from the Queue's `status.aws.queueArn` / `queueUrl` once it exists.
4. **Names.** Both registry XRs get the `UploadBucket`'s `metadata.name`, so their Secrets are
   `bucket-<name>` and `queue-<name>`.

## What stays enforced

The registry's Guardrails apply to the Bucket and the Queue as to any other: the team's XRD can't turn
them off. A value a Guardrail locks or forbids (say `deletionPolicy: Force` under the baselines) is
rejected on that Bucket or Queue, which reports `GuardrailViolation`; the `UploadBucket` then stays not
ready, and `kubectl describe bucket|queue <name> -n <ns>` shows why. `deletionPolicy` unset here means
each Guardrail's default (`Retain` under the baselines), and deleting the `UploadBucket` then leaves the
bucket and queue in AWS.

Tested: `tests/xrds/test_example_upload_events_render.py` (render) and `tests/e2e/test_example_upload_events.py`
(on aws-emulator: an upload under `incoming/` arrives as `ObjectCreated:Put`, one elsewhere doesn't).
