# Bucket — IAM

Crossplane acts in the AWS account it runs in via `ClusterProviderConfig/default`
(IRSA / EKS Pod Identity on the provider pods). The function needs no AWS access.

These permissions are derived from the resources the composition creates. They have not
been checked against real AWS: aws-emulator does not evaluate IAM.

## AWS — provider-aws-s3 permissions

| Feature | Actions | Resource |
|---------|---------|----------|
| bucket lifecycle | `s3:CreateBucket`, `s3:DeleteBucket`, `s3:ListBucket`, `s3:GetBucket*`, `s3:PutBucketTagging`, `s3:GetBucketTagging` | `arn:aws:s3:::*` (narrow to your naming scheme) |
| bucket settings | `s3:PutBucket*`, `s3:DeleteBucket*`, `s3:Get*Configuration`, `s3:Put*Configuration`, `s3:PutAccelerateConfiguration`, `s3:GetAccelerateConfiguration`, `s3:PutLifecycleConfiguration`, `s3:GetLifecycleConfiguration`, `s3:PutReplicationConfiguration`, `s3:GetReplicationConfiguration`, `s3:PutEncryptionConfiguration`, `s3:GetEncryptionConfiguration`, `s3:PutInventoryConfiguration`, `s3:GetInventoryConfiguration`, `s3:PutAnalyticsConfiguration`, `s3:GetAnalyticsConfiguration`, `s3:PutMetricsConfiguration`, `s3:GetMetricsConfiguration`, `s3:PutIntelligentTieringConfiguration`, `s3:GetIntelligentTieringConfiguration` | same |
| object lock | `s3:PutBucketObjectLockConfiguration`, `s3:GetBucketObjectLockConfiguration` | same |
| `deletionPolicy: Force` | `s3:ListBucketVersions`, `s3:DeleteObject`, `s3:DeleteObjectVersion` | `arn:aws:s3:::*`, `arn:aws:s3:::*/*` |
| replication | `iam:PassRole` | the role in `replicationConfiguration.role` |
| directory buckets | `s3express:CreateBucket`, `s3express:DeleteBucket`, `s3express:ListAllMyDirectoryBuckets`, `s3express:PutBucketPolicy`, `s3express:GetBucketPolicy`, `s3express:DeleteBucketPolicy`, `s3express:PutEncryptionConfiguration`, `s3express:GetEncryptionConfiguration`, `s3express:PutLifecycleConfiguration`, `s3express:GetLifecycleConfiguration` | `arn:aws:s3express:*:<account>:bucket/*` |

Minimal policy for general-purpose buckets:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:CreateBucket", "s3:DeleteBucket", "s3:ListBucket", "s3:ListBucketVersions",
                 "s3:GetBucket*", "s3:PutBucket*", "s3:DeleteBucket*",
                 "s3:Get*Configuration", "s3:Put*Configuration"],
      "Resource": "arn:aws:s3:::*"
    },
    {
      "Effect": "Allow",
      "Action": ["s3:DeleteObject", "s3:DeleteObjectVersion"],
      "Resource": "arn:aws:s3:::*/*"
    }
  ]
}
```

Drop the second statement if no Guardrail allows `deletionPolicy: Force`.

## Function permissions

None. Bucket is not a data source.
