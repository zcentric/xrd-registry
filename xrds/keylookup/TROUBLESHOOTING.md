# KeyLookup — Troubleshooting

```bash
K="kubectl --context orbstack"
$K get keylookups.platform.zcentric.com -n <ns>
$K get keylookups.platform.zcentric.com <name> -n <ns> -o jsonpath='{.status}' | jq
$K -n crossplane-system logs -l pkg.crossplane.io/function=function-pythonic -c package-runtime --tail=200 | grep -i lookup  # function errors
```

## Common states

| `status.message` | Cause | Fix |
|------------------|-------|-----|
| `Found alias/platform-data` | ready | — |
| `0 keys match alias alias/platform-data in us-east-1; need exactly one` | no such alias in that region, or keyId and alias name different keys | check the alias and `aws.region`; aliases are per region |
| `2 keys match tags {...} in us-east-1; need exactly one` | tags too loose | add a tag, or use the alias |
| `key arn:… can't encrypt data at rest: its state is PendingDeletion` | the key is disabled or scheduled for deletion | cancel the deletion / enable it, or point at another key |
| `… it is AWS-managed, not customer-managed` | the alias is `aws/s3`, `aws/elasticache` … | use a customer-managed key |
| `0 keys at projects/…/cryptoKeys/…; need exactly one` | wrong project, location, ring or name | check the path; `project` defaults to the setting `gcpProject` |
| `… its primary version is DISABLED` | no enabled primary version | enable or rotate the key |
| `lookup failed: … AccessDenied …` | the function role lacks the read permissions | IAM.md |
| `set spec.gcp.project or the registry setting gcpProject` | GCP without a project | set either |

Consumers report it as `Waiting for KeyLookup <name>: <message>`, and keep what they have.

## aws-emulator gaps

- KMS is emulated; key policies and grants are not evaluated. e2e covers lookup by alias, a
  pending-deletion key, and a Bucket using the looked-up key.
- GCP is covered by render tests only (no GCP emulator).
