# NetworkLookup — IAM

The lookup runs **in the composition function** (`function-pythonic`), not in a provider.
The function uses boto3 with the default credential chain. On EKS, give the function's
service account an IAM role with the chart value `function.serviceAccountAnnotations`
(IRSA):

```yaml
function:
  serviceAccountAnnotations:
    eks.amazonaws.com/role-arn: arn:aws:iam::<account>:role/xrd-registry-function
```

boto3 is installed when the function starts (`function.pipInstall`), which needs egress to
PyPI. Without egress, mirror it and point `PIP_INDEX_URL` at the mirror with `function.env`.

## Function permissions

All read-only:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": [
      "ec2:DescribeVpcs", "ec2:DescribeVpcAttribute", "ec2:DescribeSubnets",
      "ec2:DescribeRouteTables", "ec2:DescribeInternetGateways", "ec2:DescribeNatGateways",
      "ec2:DescribeSecurityGroups", "ec2:DescribeNetworkAcls",
      "elasticache:DescribeCacheSubnetGroups", "rds:DescribeDBSubnetGroups"
    ],
    "Resource": "*"
  }]
}
```

EC2 `Describe*` calls do not support resource-level restrictions, so `Resource` must be `*`.

## Provider permissions

None. A NetworkLookup composes no managed resources.
