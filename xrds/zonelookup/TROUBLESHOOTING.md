# ZoneLookup — Troubleshooting

```bash
K="kubectl --context orbstack"
$K get zonelookups.platform.zcentric.com -n <ns>
$K get zonelookups.platform.zcentric.com <name> -n <ns> -o jsonpath='{.status}' | jq
$K -n crossplane-system logs -l pkg.crossplane.io/function=function-pythonic -c package-runtime --tail=200 | grep -i lookup  # function errors
```

## Common states

| `status.message` | Cause | Fix |
|------------------|-------|-----|
| `Found example.com (Z0…)` | ready | — |
| `0 public zones match name example.com; need exactly one` | no such zone, or only a private one | check the name; set `privateZone: true` (or `vpcId`) for a private zone |
| `2 public zones match name example.com; need exactly one` | two zones with the same name and visibility (e.g. an old one left behind) | add `tags` or use `zoneId` |
| `2 private zones match name internal.example.com; need exactly one` | private zones of the same name in several VPCs | add `vpcId` |
| `0 zones match id Z…` | wrong id, or `name` names another zone | check both |
| `2 zones match dnsName example.com in project p; need exactly one` | GCP public and private zone share the name | set `visibility` or `name` |
| `lookup failed: … AccessDenied …` / `403 …` | the function lacks the read permissions | IAM.md |
| `lookup failed, keeping result from …` | a transient error after a good lookup | none; the last result stays published and it retries |
| `set spec.gcp.project or the registry setting gcpProject` | GCP without a project | set either |

Consumers report it as `Waiting for ZoneLookup <name>: <message>`, and keep the records they have.

## aws-emulator gaps

- Route53 hosted zones are emulated (Certificate's e2e creates records in them). Whether the
  emulator implements `ListHostedZonesByName` paging and `ListTagsForResources` is checked by
  `tests/e2e/test_dnsrecord.py`; if a call is missing the lookup reports `lookup failed: …`.
- Private zones need a VPC association; the e2e tests use public zones only.
- GCP is covered by render tests only (no GCP emulator).
