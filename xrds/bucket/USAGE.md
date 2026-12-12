# Bucket — Usage

## Shared fields

| Field | Required | Default | Description |
|-------|----------|---------|-------------|
| `spec.name` | yes | | The bucket name (S3 bucket names are global). Lowercase, digits, `-`, 3–63 chars. Immutable. |
| `spec.provider` | yes | | `aws`. Immutable. |
| `spec.tags` | no | `{}` | Tags on the bucket. `managed-by`, `xr-namespace`, `xr-name` are set by the platform; setting them is rejected. |
| `spec.deletionPolicy` | no | Guardrail default, else `Retain` | See [Deletion](#deletion). |
| `spec.writeConnectionSecretToRef.name` | no | `bucket-<metadata.name>` | Name of the Secret apps read. See [Connection Secret](#connection-secret). |

## `spec.aws`

Every input of `terraform-aws-modules/s3-bucket/aws@5.18.0`, camelCased, with the module's
types and nesting. Defaults are the module's defaults, applied when the field is unset (a
Guardrail `defaults` or `locked` value takes precedence). Fields the platform has locked can
be left unset or set to the locked value; anything else is rejected.

Placeholders `_S3_BUCKET_ID_`, `_S3_BUCKET_ARN_` and `_AWS_ACCOUNT_ID_` in `policy` are
replaced, as in the module. `policy` is merged with the statements the `attach*` flags
generate into one bucket policy; duplicate `Sid`s are rejected.

| Field | Type | Default | Maps to | Module variable |
|-------|------|---------|---------|-----------------|
| `accelerationStatus` | string |  | BucketAccelerateConfiguration.spec.forProvider.status | `acceleration_status` |
| `accessLogDeliveryPolicySourceAccounts` | []string |  | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `access_log_delivery_policy_source_accounts` |
| `accessLogDeliveryPolicySourceBuckets` | []string |  | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `access_log_delivery_policy_source_buckets` |
| `accessLogDeliveryPolicySourceOrganizations` | []string |  | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `access_log_delivery_policy_source_organizations` |
| `acl` | string |  | BucketACL.spec.forProvider.acl | `acl` |
| `allowedKmsKeyArn` | string |  | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `allowed_kms_key_arn` |
| `analyticsConfiguration` | map[object] |  | BucketAnalyticsConfiguration (one per key) | `analytics_configuration` |
| `analyticsSelfSourceDestination` | boolean | `false` | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `analytics_self_source_destination` |
| `analyticsSourceAccountId` | string |  | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `analytics_source_account_id` |
| `analyticsSourceBucketArn` | string |  | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `analytics_source_bucket_arn` |
| `attachAccessLogDeliveryPolicy` | boolean | `false` | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `attach_access_log_delivery_policy` |
| `attachAnalyticsDestinationPolicy` | boolean | `false` | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `attach_analytics_destination_policy` |
| `attachCloudtrailLogDeliveryPolicy` | boolean | `false` | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `attach_cloudtrail_log_delivery_policy` |
| `attachDenyIncorrectEncryptionHeaders` | boolean | `false` | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `attach_deny_incorrect_encryption_headers` |
| `attachDenyIncorrectKmsKeySse` | boolean | `false` | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `attach_deny_incorrect_kms_key_sse` |
| `attachDenyInsecureTransportPolicy` | boolean | `false` | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `attach_deny_insecure_transport_policy` |
| `attachDenySsecEncryptedObjectUploads` | boolean | `false` | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `attach_deny_ssec_encrypted_object_uploads` |
| `attachDenyUnencryptedObjectUploads` | boolean | `false` | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `attach_deny_unencrypted_object_uploads` |
| `attachElbLogDeliveryPolicy` | boolean | `false` | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `attach_elb_log_delivery_policy` |
| `attachInventoryDestinationPolicy` | boolean | `false` | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `attach_inventory_destination_policy` |
| `attachLbLogDeliveryPolicy` | boolean | `false` | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `attach_lb_log_delivery_policy` |
| `attachPolicy` | boolean | `false` | BucketPolicy.spec.forProvider.policy | `attach_policy` |
| `attachPublicPolicy` | boolean | `true` | BucketPublicAccessBlock created only when true | `attach_public_policy` |
| `attachRequireLatestTlsPolicy` | boolean | `false` | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `attach_require_latest_tls_policy` |
| `attachWafLogDeliveryPolicy` | boolean | `false` | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `attach_waf_log_delivery_policy` |
| `availabilityZoneId` | string |  | DirectoryBucket.spec.forProvider.location[0].name (+ bucket name suffix) | `availability_zone_id` |
| `blockPublicAcls` | boolean | `true` | BucketPublicAccessBlock.spec.forProvider.blockPublicAcls | `block_public_acls` |
| `blockPublicPolicy` | boolean | `true` | BucketPublicAccessBlock.spec.forProvider.blockPublicPolicy | `block_public_policy` |
| `bucketNamespace` | string |  | Bucket.spec.forProvider.bucketNamespace | `bucket_namespace` |
| `controlObjectOwnership` | boolean | `false` | BucketOwnershipControls created only when true | `control_object_ownership` |
| `corsRule` | []object |  | BucketCorsConfiguration.spec.forProvider.corsRule | `cors_rule` |
| `dataRedundancy` | string |  | DirectoryBucket.spec.forProvider.dataRedundancy | `data_redundancy` |
| `expectedBucketOwner` | string |  | expectedBucketOwner on ACL/versioning/SSE/website/lifecycle/CORS/accelerate/request-payment/object-lock MRs | `expected_bucket_owner` |
| `grant` | []object |  | BucketACL.spec.forProvider.accessControlPolicy.grant | `grant` |
| `ignorePublicAcls` | boolean | `true` | BucketPublicAccessBlock.spec.forProvider.ignorePublicAcls | `ignore_public_acls` |
| `intelligentTiering` | map[object] |  | BucketIntelligentTieringConfiguration (one per key) | `intelligent_tiering` |
| `inventoryConfiguration` | map[object] |  | BucketInventory (one per key) | `inventory_configuration` |
| `inventorySelfSourceDestination` | boolean | `false` | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `inventory_self_source_destination` |
| `inventorySourceAccountId` | string |  | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `inventory_source_account_id` |
| `inventorySourceBucketArn` | string |  | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `inventory_source_bucket_arn` |
| `isDirectoryBucket` | boolean | `false` | composes DirectoryBucket instead of Bucket | `is_directory_bucket` |
| `lbLogDeliveryPolicySourceOrganizations` | []string |  | BucketPolicy.spec.forProvider.policy (statement generated as the module does) | `lb_log_delivery_policy_source_organizations` |
| `lifecycleRule` | []object |  | BucketLifecycleConfiguration.spec.forProvider.rule | `lifecycle_rule` |
| `locationType` | string |  | DirectoryBucket.spec.forProvider.location[0].type | `location_type` |
| `logging` | object |  | BucketLogging.spec.forProvider | `logging` |
| `metricConfiguration` | []object |  | BucketMetric (one per item) | `metric_configuration` |
| `objectLockConfiguration` | object |  | BucketObjectLockConfiguration.spec.forProvider.{rule,token} | `object_lock_configuration` |
| `objectLockEnabled` | boolean | `false` | Bucket.spec.forProvider.objectLockEnabled | `object_lock_enabled` |
| `objectOwnership` | string | `BucketOwnerEnforced` | BucketOwnershipControls.spec.forProvider.rule.objectOwnership | `object_ownership` |
| `owner` | map[string] |  | BucketACL.spec.forProvider.accessControlPolicy.owner | `owner` |
| `policy` | string |  | BucketPolicy.spec.forProvider.policy | `policy` |
| `region` | string | required | every MR .spec.forProvider.region | `region` |
| `replicationConfiguration` | object |  | BucketReplicationConfiguration.spec.forProvider.{role,rule} | `replication_configuration` |
| `requestPayer` | string |  | BucketRequestPaymentConfiguration.spec.forProvider.payer | `request_payer` |
| `restrictPublicBuckets` | boolean | `true` | BucketPublicAccessBlock.spec.forProvider.restrictPublicBuckets | `restrict_public_buckets` |
| `serverSideEncryptionConfiguration` | object |  | BucketServerSideEncryptionConfiguration.spec.forProvider.rule | `server_side_encryption_configuration` |
| `skipDestroyPublicAccessBlock` | boolean | `true` | BucketPublicAccessBlock.spec.forProvider.skipDestroy | `skip_destroy_public_access_block` |
| `transitionDefaultMinimumObjectSize` | string |  | BucketLifecycleConfiguration.spec.forProvider.transitionDefaultMinimumObjectSize | `transition_default_minimum_object_size` |
| `type` | string | `Directory` | DirectoryBucket.spec.forProvider.type | `type` |
| `versioning` | map[string] |  | BucketVersioning.spec.forProvider.{versioningConfiguration,mfa} | `versioning` |
| `website` | object |  | BucketWebsiteConfiguration.spec.forProvider | `website` |

Module inputs not in the schema:

| Module variable | Why |
|-----------------|-----|
| `bucket` | shared field: spec.name names the bucket |
| `bucket_prefix` | names are deterministic from spec.name (Crossplane must know the name to manage it) |
| `create_bucket` | the XR existing is what creates the bucket |
| `create_file_system_security_group` | S3 Files (submodule) has no MR in provider-aws-s3 v2.10.0 |
| `create_metadata_configuration` | no S3 metadata configuration MR in provider-aws-s3 v2.10.0 |
| `file_system_security_group_egress_rules` | S3 Files (submodule) has no MR in provider-aws-s3 v2.10.0 |
| `file_system_security_group_ingress_rules` | S3 Files (submodule) has no MR in provider-aws-s3 v2.10.0 |
| `file_system_security_group_tags` | S3 Files (submodule) has no MR in provider-aws-s3 v2.10.0 |
| `file_system_security_group_vpc_id` | S3 Files (submodule) has no MR in provider-aws-s3 v2.10.0 |
| `file_systems` | S3 Files (submodule) has no MR in provider-aws-s3 v2.10.0 |
| `force_destroy` | shared field: spec.deletionPolicy Force sets forceDestroy |
| `metadata_encryption_configuration` | no S3 metadata configuration MR in provider-aws-s3 v2.10.0 |
| `metadata_inventory_table_configuration_state` | no S3 metadata configuration MR in provider-aws-s3 v2.10.0 |
| `metadata_journal_table_record_expiration` | no S3 metadata configuration MR in provider-aws-s3 v2.10.0 |
| `metadata_journal_table_record_expiration_days` | no S3 metadata configuration MR in provider-aws-s3 v2.10.0 |
| `putin_khuylo` | module-specific toggle, not a bucket setting |
| `tags` | shared field: spec.tags |

Inputs that need the account id (`attachWafLogDeliveryPolicy`, self-destination
inventory/analytics, `_AWS_ACCOUNT_ID_`, directory buckets, analytics export without
`destinationAccountId`) read it from the chart value `aws.accountId`; if it is empty the
XR reports `InvalidSpec` naming the field.

## Examples

### Minimal

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Bucket
metadata:
  name: assets
  namespace: default
spec:
  name: example-assets
  provider: aws
  aws:
    region: us-east-1
```

### Full

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Bucket
metadata:
  name: logs
  namespace: default
spec:
  name: example-logs
  provider: aws
  deletionPolicy: Delete
  writeConnectionSecretToRef:
    name: logs-bucket             # default: bucket-logs
  tags:
    team: platform
    cost-center: "1234"
  aws:
    region: us-east-1
    controlObjectOwnership: true
    objectOwnership: BucketOwnerEnforced
    versioning:
      enabled: "true"
    serverSideEncryptionConfiguration:
      rule:
        bucketKeyEnabled: true
        applyServerSideEncryptionByDefault:
          sseAlgorithm: AES256
    attachDenyInsecureTransportPolicy: true
    attachRequireLatestTlsPolicy: true
    attachPolicy: true
    policy: |
      {"Version":"2012-10-17","Statement":[{"Sid":"AllowReadFromRole","Effect":"Allow",
        "Principal":{"AWS":"arn:aws:iam::000000000000:role/reader"},
        "Action":"s3:GetObject","Resource":"_S3_BUCKET_ARN_/*"}]}
    lifecycleRule:
    - id: expire-old
      enabled: true
      filter:
        prefix: tmp/
      expiration:
        days: 30
      noncurrentVersionExpiration:
        days: 7
    - id: archive
      enabled: true
      filter:
        prefix: archive/
        tags: { tier: cold }
      transition:
      - days: 90
        storageClass: GLACIER
    corsRule:
    - allowedMethods: [GET]
      allowedOrigins: ["https://example.com"]
      maxAgeSeconds: 3000
    intelligentTiering:
      general:
        status: Enabled
        tiering:
          ARCHIVE_ACCESS: { days: 180 }
    metricConfiguration:
    - name: whole-bucket
```

### In a Helm chart

```yaml
# templates/bucket.yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Bucket
metadata:
  name: {{ .Release.Name }}
spec:
  name: {{ .Release.Name }}-{{ .Release.Namespace }}
  provider: aws
  aws: {{- toYaml .Values.bucket.aws | nindent 4 }}
```

```yaml
# values.yaml
bucket:
  aws:
    region: us-east-1
    lifecycleRule:
    - id: expire-tmp
      enabled: true
      filter: { prefix: tmp/ }
      expiration: { days: 7 }
```

## Connection Secret

Once the bucket exists, the composition writes a Secret for the app, in the XR's namespace:
`bucket-<metadata.name>`, or `spec.writeConnectionSecretToRef.name`. Use it with `envFrom`.

| Key | Value |
|-----|-------|
| `BUCKET_NAME` | bucket name |
| `BUCKET_REGION` | region |
| `BUCKET_ARN` | ARN |
| `BUCKET_URL` | `s3://<name>` |
| `BUCKET_ENDPOINT` | regional domain name, e.g. `<name>.s3.us-east-1.amazonaws.com` (general-purpose buckets) |

It holds no credentials: give the app's own role (IRSA, Pod Identity) access to the bucket.
Until the bucket exists there is no Secret, so a pod that uses it waits instead of starting
without a bucket name.

To pick the name yourself:

```yaml
spec:
  writeConnectionSecretToRef:
    name: assets-s3           # default: bucket-<metadata.name>
```

The app reads it with `envFrom`:

```yaml
envFrom:
- secretRef: { name: bucket-assets }
```

## Deletion

| `deletionPolicy` | While it exists | When the XR is deleted |
|------------------|-----------------|------------------------|
| `Delete` | — | bucket deleted in AWS; fails (and keeps retrying) while it still has objects |
| `Retain` | MRs are `Observe, Create, Update, LateInitialize` | **bucket and settings left in AWS** |
| `Force` | `forceDestroy: true` on the bucket | bucket deleted **with all its objects** — data loss |

S3 has no deletion-protection flag, so `Retain` protects only through the management policies.

To delete a `Retain` bucket: set `deletionPolicy: Delete` (or `Force`), wait until the XR is
`SYNCED=True`, then delete the XR. With Helm: `helm upgrade` with the new value, then
`helm uninstall`. The baseline Guardrail does not allow `Force`; ask the platform team for
an exception if you really need it.

## Status

| Field | Description |
|-------|-------------|
| `status.message` | `Composed`, or the rejection reason and message |
| `status.arn` | Bucket ARN |
| `status.bucketDomainName` | `<name>.s3.amazonaws.com` |
| `status.bucketRegionalDomainName` | `<name>.s3.<region>.amazonaws.com` |
| `status.websiteEndpoint` | Set when `website` is configured |
| `status.guardrails.applied` | Guardrails that applied to this XR |
| `status.guardrails.exceptions` | Guardrail exceptions used (audit) |
