# ZoneLookup — IAM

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
    "Action": ["route53:GetHostedZone", "route53:ListHostedZones", "route53:ListHostedZonesByName",
               "route53:ListTagsForResources"],
    "Resource": "*"
  }]
}
```

| Action | When |
|--------|------|
| `route53:ListHostedZonesByName` | lookups by `name` |
| `route53:GetHostedZone` | every lookup (name servers, VPCs), and lookups by `zoneId` |
| `route53:ListHostedZones` | lookups by `tags` only |
| `route53:ListTagsForResources` | lookups with `tags` |

`GetHostedZone` and `ListTagsForResources` can be narrowed to `arn:aws:route53:::hostedzone/<id>`;
the two list actions have no resource. Reading zones does not let the function change any record.

## GCP

The function uses `google-auth` default credentials (Workload Identity, see networklookup IAM.md)
with the `ndev.clouddns.readonly` scope, and needs `dns.managedZones.get` and `dns.managedZones.list`
in the zone's project: `roles/dns.reader`.

## Provider permissions

None. A ZoneLookup composes no managed resources.
