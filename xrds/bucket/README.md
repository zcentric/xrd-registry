# Bucket

An object storage bucket. App teams declare a name, a cloud and a region; the platform's
Guardrails decide the security settings (public access, TLS, ownership, encryption) and the
composition builds every resource needed for that bucket. Use it for anything that needs an
S3 bucket. On AWS, `isDirectoryBucket: true` gives an S3 Express One Zone directory bucket.

## Minimal example

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Bucket
metadata: { name: assets, namespace: my-team }
spec:
  name: my-team-assets
  provider: aws
  aws:
    region: us-east-1
```

## What gets created

Modelled on `terraform-aws-modules/s3-bucket/aws@5.18.0`, root module and `notification` submodule
(see [reference.yaml](reference.yaml)): 68 module inputs are fields under `spec.aws` (the submodule's under
`spec.aws.notification`), 21 are not (each with its reason in USAGE.md).
Each MR below is created only when the fields that drive it are set, exactly as the module does.

| Cloud | Resources (`s3.aws.m.upbound.io/v1beta1`) |
|-------|-----------|
| aws | `Bucket` (or `DirectoryBucket`), `BucketAbac` (general-purpose buckets: tag-based provider IAM, see IAM.md), `BucketPublicAccessBlock` (on by default), `BucketPolicy` (module statements + your `policy`), `BucketOwnershipControls`, `BucketACL`, `BucketVersioning`, `BucketServerSideEncryptionConfiguration`, `BucketLifecycleConfiguration`, `BucketReplicationConfiguration`, `BucketLogging`, `BucketWebsiteConfiguration`, `BucketCorsConfiguration`, `BucketAccelerateConfiguration`, `BucketRequestPaymentConfiguration`, `BucketObjectLockConfiguration`, `BucketIntelligentTieringConfiguration` (one per key), `BucketMetric` (one per item), `BucketInventory` (one per key), `BucketAnalyticsConfiguration` (one per key), `BucketNotification` with the targets' `QueuePolicy` (sqs) / `TopicPolicy` (sns) / `Permission` (lambda) (`aws.notification`, the module's notification submodule) |

The bucket is created first, then `BucketAbac`; every other resource waits until ABAC is on.

## Connecting an app

Once the bucket exists, apps read the Secret `bucket-<metadata.name>`: `BUCKET_NAME`,
`BUCKET_REGION`, `BUCKET_ARN`, `BUCKET_URL`, `BUCKET_ENDPOINT`. It holds no credentials; the
app's own role gets bucket access. See USAGE.md "Connection Secret".

## Guardrails

The platform team decides policy by deploying `Guardrail` resources (see the root
AGENTS.md). A suggested baseline is in
[examples/guardrail-baseline.yaml](examples/guardrail-baseline.yaml) — not installed by
default. In plain words it keeps the bucket private (all four public-access blocks on),
turns ACLs off (`BucketOwnerEnforced`), denies plain-HTTP and pre-TLS-1.2 requests, rejects
public canned ACLs, turns on versioning and AES256 encryption unless the team chooses
otherwise (with S3 Bucket Keys on), and allows `Retain` or `Delete` but not `Force`. A
commented-out `encryptionKey` lock switches every bucket to SSE-KMS with your
customer-managed key (one region per Guardrail).

## Dependencies

None.

See [USAGE.md](USAGE.md), [IAM.md](IAM.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
