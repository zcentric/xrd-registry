# DnsRecord — IAM

## AWS: provider permissions

[iam/provider-policy.json](iam/provider-policy.json), for `provider-aws-route53`.

| Sid | Allows | Scoped by |
|-----|--------|-----------|
| `Read` | `route53:GetHostedZone`, `ListResourceRecordSets`, `GetChange` (the provider reads the zone's name, the record, and waits for the change to be in sync) | nothing (reads) |
| `Route53Records` | `route53:ChangeResourceRecordSets`: create, update and delete records | record type: every type but `NS` and `SOA` (`route53:ChangeResourceRecordSetsRecordTypes`). Zones: `hostedzone/*` as shipped |

**Not scoped by the `managed-by` tag.** Route53 records cannot be tagged, and
`ChangeResourceRecordSets` has no tag condition key, so it is the one unscoped grant (listed in
`UNSCOPED` in `tests/test_xrd_consistency.py`). What limits it:

- **Zones.** Replace `arn:aws:route53:::hostedzone/*` with the ARNs of the zones app teams may write to
  (`status.aws.arn` of their ZoneLookups). Zones not listed, such as the apex zone of your company
  domain, are then out of reach.
- **Record types.** NS (delegating a subdomain to someone else) and SOA cannot be changed. Matches the
  suggested baseline Guardrail. Add `NS` to the list if you allow delegations.
- **Names**, optionally: `route53:ChangeResourceRecordSetsNormalizedRecordNames` with `ForAllValues:StringLike`,
  e.g. `["*.apps.example.com"]`, keeps records under one subdomain.

A compromised provider can still change any non-NS/SOA record in the zones the policy names, including
ones Crossplane did not create; with `allowOverwrite: false` (the suggested baseline) a DnsRecord itself
never takes over an existing record. If the same role also serves Certificate, its
`Route53ValidationRecords` statement is separate and stays as it is.

## GCP: provider permissions

The provider's service account needs, in the zone's project: `dns.changes.create`, `dns.changes.get`,
`dns.managedZones.get`, `dns.resourceRecordSets.create`, `.delete`, `.get`, `.list`, `.update`
(`roles/dns.admin` has them, but also lets it create and delete zones). Record sets carry no labels, so
there is no label-based scoping either. To limit it to some zones, grant the permissions on those zones
only (managed-zone IAM: `gcloud dns managed-zones add-iam-policy-binding <zone> --role=<custom role>`).

## Function permissions

None: the composition only reads the ZoneLookup's status. The lookup's own permissions are in
[zonelookup/IAM.md](../zonelookup/IAM.md).
