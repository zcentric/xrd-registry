# DnsRecord — Troubleshooting

```bash
K="kubectl --context orbstack"
$K get dnsrecords.platform.zcentric.com -n <ns>                      # FQDN, TYPE, MESSAGE
$K describe dnsrecords.platform.zcentric.com <name> -n <ns>          # Synced / Ready conditions and events
$K get records.route53.aws.m.upbound.io -n <ns> -o wide              # AWS: the composed Record
$K get recordsets.dns.gcp.m.upbound.io -n <ns> -o wide               # GCP: the composed RecordSet
$K get records.route53.aws.m.upbound.io -n <ns> -l crossplane.io/composite=<name> \
   -o jsonpath='{.items[0].status.conditions}' | jq                  # provider errors
```

## Common states

| Message / condition | Cause | Fix |
|---------------------|-------|-----|
| `Waiting for ZoneLookup public: not found` | no ZoneLookup with that name in the namespace | create it, or fix `zoneRef.name` |
| `Waiting for ZoneLookup public: 0 public zones match …` | the lookup found no zone | see [zonelookup TROUBLESHOOTING](../zonelookup/TROUBLESHOOTING.md) |
| `InvalidSpec: spec.zoneRef: ZoneLookup public has no aws zone` | the lookup is for the other cloud | point at a lookup of the same provider |
| `InvalidSpec: spec.recordName 'x.other.com.' is not in zone example.com` | absolute name outside the zone | fix the name or the zone |
| `InvalidSpec: … the zone apex needs the zone's DNS name` | `@` / `""` with only `gcp.managedZone` (or `aws.zoneId`) | set `gcp.domain`, use `zoneRef`, or an absolute `recordName` |
| `InvalidSpec: spec.records: a record needs values` | no `records` (and no alias / routing policy) | set `records` |
| `InvalidSpec: … an alias record has no values` | `records` together with `aws.alias` | drop `records` |
| `GuardrailViolation: spec.type value 'NS' is forbidden by Guardrail …` | baseline forbids NS/SOA | ask the platform team for an exception |
| `GuardrailViolation: spec.aws.allowOverwrite is locked to False …` | baseline forbids taking over records | delete the existing record first, or ask for an exception |
| Record `Synced=False`: `Tried to create resource record set … but it already exists` | a record of that name and type exists (made by hand, another XR, Terraform) | remove it, or `aws.allowOverwrite: true` where the Guardrail allows |
| Record `Synced=False`: `AccessDenied … ChangeResourceRecordSets` | the zone or type is not in the provider policy | IAM.md |
| Record `Synced=False`: `InvalidChangeBatch … RRSet with DNS name … is not permitted in zone …` | `aws.fullName` outside the zone | fix the name |
| GCP `Synced=False`: `… Invalid value for 'entity.change.additions[0].rrdata'` | TXT value with spaces not quoted | quote it: `'"a b"'` |

A name or type change is rejected by the schema (immutable): the clouds replace a record to rename
it, which Crossplane can't do. Make a new XR and delete the old one.

## aws-emulator gaps

- Route53 hosted zones and records are emulated; records are not served by any DNS server, so e2e
  checks them with `ListResourceRecordSets`.
- Alias targets and health checks are not validated; routing policies are stored, not applied.
- aws-emulator does not evaluate IAM, so the record-type condition of the provider policy is not tested.
- GCP is covered by render tests only (no GCP emulator).
