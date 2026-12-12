# Cache — IAM

Crossplane works in the AWS account it runs in, through `ClusterProviderConfig/default`
(IRSA or EKS Pod Identity on the provider pods). A Cache needs no function permissions of its
own. The `NetworkLookup` it references does; see
[networklookup/IAM.md](../networklookup/IAM.md).

These permissions come from the resources the composition creates. They have not been
checked against real AWS, because aws-emulator does not evaluate IAM.

## AWS — provider permissions

| Provider | Actions | Resource |
|----------|---------|----------|
| provider-aws-elasticache | `elasticache:Create*`, `Modify*`, `Delete*`, `Describe*`, `List*` on replication groups, cache clusters, global replication groups, subnet groups, parameter groups; `elasticache:AddTagsToResource`, `RemoveTagsFromResource`, `ListTagsForResource`; `elasticache:CreateSnapshot` (final snapshot) | `arn:aws:elasticache:*:<account>:*` |
| provider-aws-ec2 | `ec2:CreateSecurityGroup`, `DeleteSecurityGroup`, `DescribeSecurityGroups`, `AuthorizeSecurityGroupIngress`, `AuthorizeSecurityGroupEgress`, `RevokeSecurityGroupIngress`, `RevokeSecurityGroupEgress`, `DescribeSecurityGroupRules`, `ModifySecurityGroupRules`, `CreateTags`, `DeleteTags` | security groups in your VPCs |
| provider-aws-cloudwatchlogs | `logs:CreateLogGroup`, `DeleteLogGroup`, `DescribeLogGroups`, `PutRetentionPolicy`, `TagResource`, `UntagResource`, `ListTagsForResource` | `arn:aws:logs:*:<account>:log-group:/aws/elasticache/*` |
| (all) | `iam:CreateServiceLinkedRole` for `elasticache.amazonaws.com` (first cache in an account) | `arn:aws:iam::<account>:role/aws-service-role/elasticache.amazonaws.com/*` |
| `kmsKeyArn` | `kms:CreateGrant`, `kms:DescribeKey` | that key |
| log delivery | `logs:CreateLogDelivery`, `GetLogDelivery`, `UpdateLogDelivery`, `DeleteLogDelivery`, `ListLogDeliveries` | `*` |

The auth token is read from a Kubernetes Secret by the provider, not from AWS.

## Function permissions

None for Cache itself.
