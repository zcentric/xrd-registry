# KeyLookup — IAM

## AWS

The lookup runs **in the composition function** (`function-pythonic`), not in a provider,
with the function's credentials (IRSA via the chart value `function.serviceAccountAnnotations`;
see [networklookup/IAM.md](../networklookup/IAM.md) for the set-up).

## Function permissions

All read-only:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": ["kms:DescribeKey", "kms:ListAliases", "kms:ListKeys", "kms:ListResourceTags"],
    "Resource": "*"
  }]
}
```

`kms:ListKeys` and `kms:ListResourceTags` are needed only for lookups by `tags`. To narrow
`DescribeKey`, `ListAliases` and `ListResourceTags`, list the key ARNs (or grant them in the key
policies) instead of `*`; `ListKeys` has no resource. Reading key metadata does not let the
function encrypt or decrypt anything.

The XRs that use the key need more, but on the provider or app side: ElastiCache needs the
provider role to `kms:CreateGrant` / `kms:DescribeKey` on the key (cache IAM.md), and S3 needs
the apps to `kms:GenerateDataKey` / `kms:Decrypt` (bucket IAM.md).

## GCP

The function uses `google-auth` default credentials (Workload Identity, see
networklookup IAM.md) with the `cloudkms` scope, and needs `cloudkms.cryptoKeys.get` on the
key or key ring: `roles/cloudkms.viewer`.

## Provider permissions

None. A KeyLookup composes no managed resources.
