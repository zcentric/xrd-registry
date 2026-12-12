# NetworkLookup — Troubleshooting

```bash
K="kubectl --context orbstack"
$K get networklookups.platform.zcentric.com -n <ns>
$K get networklookups.platform.zcentric.com <name> -n <ns> -o jsonpath='{.status}' | jq
$K -n crossplane-system logs -l pkg.crossplane.io/function=function-pythonic -c package-runtime --tail=200 | grep -i lookup  # function errors
```

## Common states

| Message | Cause | Fix |
|---------|-------|-----|
| `set vpcId or vpcTags` (rejected at apply) | nothing to search by | add one |
| `0 VPCs match tags {…} in <region>; need exactly one` | wrong tags or region, or the function sees another account | check the tags in the console; check which role the function runs as |
| `2 VPCs match …` | the tags aren't unique | add a tag, or use `vpcId` |
| `lookup failed: … UnauthorizedOperation / AccessDenied` | the function's role lacks a read action | add the actions in IAM.md |
| `lookup failed: Unable to locate credentials` | no IRSA on the function | set `function.serviceAccountAnnotations` |
| `lookup failed, keeping result from <time>: …` | AWS failed after an earlier success | the published values are still the last good ones; fix the error |
| `ModuleNotFoundError: boto3` in function logs | the function started without PyPI access | see IAM.md (`function.pipInstall`, mirror) |
| a tier list is empty | the subnets' Name tags don't follow `<name>-<suffix>-<az>` | set `subnetSuffixes`, or reference subnets by id in the consumer |
| change in AWS not reflected | results are cached for 300 s | wait, or touch the spec |
| `0 networks named <n> in project <p>; need exactly one` (GCP) | wrong name or project | check `gcloud compute networks list --project <p>`; set `gcp.project` for a Shared VPC host |
| `set spec.gcp.project or the registry setting gcpProject …` (GCP) | no project to search | set `gcp.project` in the spec or chart value `gcp.project` |
| `lookup failed: 403 …` (GCP) | the function's service account lacks `roles/compute.networkViewer` | see IAM.md |
| `lookup failed: Your default credentials were not found` (GCP) | no Workload Identity on the function | set `function.serviceAccountAnnotations` |

## Emulator gaps

- GCP has no emulator here: the GCP lookup is covered by render tests against a fake Compute
  API only (`tests/xrds/test_networklookup_gcp_render.py`).

## aws-emulator gaps

- e2e covers tag lookup, tiering of private and elasticache subnets, AZs, and a no-match
  that is not ready. Other outputs (NAT, IGW, IPv6, subnet groups, secondary CIDRs) are
  covered by unit tests with botocore Stubber only.
- Locally the function reaches the emulator through `AWS_ENDPOINT_URL` in
  `hack/values-local.yaml`. On a real cluster that value must not be set.
