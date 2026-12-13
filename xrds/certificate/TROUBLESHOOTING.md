# Certificate — Troubleshooting

Commands assume the local cluster; on a real cluster use its context explicitly.

```bash
K="kubectl --context orbstack"
$K get certificates.platform.zcentric.com -n <ns>
$K describe certificates.platform.zcentric.com <xr> -n <ns>   # status.message, conditions, events
$K get managed -n <ns>                                        # composed resources
$K describe <mr-kind> <mr> -n <ns>                            # provider error
```

`certificate` is also the short name of the providers' `Certificate` MRs (and of cert-manager's, if installed): use
the full name `certificates.platform.zcentric.com` for the XR.

## Common states

| Message / condition | Cause | Fix |
|---------------------|-------|-----|
| `spec.aws is required when provider is aws` | missing cloud block | add `spec.aws` (or `spec.gcp: {}`) |
| `GuardrailViolation: …` | a field is locked to another value, a value is forbidden, or the deletionPolicy isn't allowed | change the XR, or ask the platform team for an exception in the named Guardrail |
| `GuardrailConflict` / `GuardrailInvalid` | two Guardrails disagree / a Guardrail is broken | platform team: `kubectl get guardrails`, read status |
| `InvalidSpec: spec.validationMethod EMAIL: gcp validates by DNS or LOAD_BALANCER` (or `LOAD_BALANCER` on aws) | a method the cloud doesn't have | `DNS` works on both |
| `InvalidSpec: spec.dnsZone (aws.zoneId) or aws.zones: no Route53 zone …` / `… no Cloud DNS zone …` | DNS validation, records to create, and no zone for a domain | set `dnsZone` (or `aws.zones` / `gcp.zones` for domains in other zones), or turn record creation off and create `status.validationRecords` yourself |
| `InvalidSpec: spec.validationMethod: wildcard domains need DNS validation on GCP` | load balancer authorization can't cover `*.` | `validationMethod: DNS` |
| `domainName is immutable` | the clouds replace a certificate to change its domains | create a new Certificate, move users to it, delete the old one |
| AWS: only the `Certificate` at first, records one reconcile later | record names come from ACM | normal |
| AWS: XR not Ready, `CertificateValidation` not Ready, `status.certificateStatus: PENDING_VALIDATION` | ACM hasn't seen the records yet (minutes; up to hours with slow DNS), or the zone isn't the domain's authoritative zone | check `status.validationRecords` resolve publicly (`dig CNAME <name>`); the zone must be the one delegated for the domain |
| AWS: `VALIDATION_TIMED_OUT` | not validated within 72 hours | fix DNS, then create a new Certificate (ACM won't retry it) |
| AWS: `CAA` error in `status.aws` / ACM console | a CAA record on the domain doesn't allow `amazon.com` | add `CAA 0 issue "amazon.com"` |
| GCP: XR Ready but `status.certificateStatus: PENDING_VALIDATION` | the GCP certificate MR is Ready when it exists; Google provisions it afterwards | wait; read `status.gcp.authorizationAttemptInfo` / `provisioningIssue` |
| GCP: only `DnsAuthorization`s at first | the certificate names their ids | normal |
| `DeleteCertificate … ResourceInUseException` on the AWS `Certificate` MR | a load balancer / CloudFront still uses it | detach it; Crossplane retries |

## Deletion didn't delete

`deletionPolicy: Retain` (the default) leaves resources in the cloud. See USAGE.md "Deletion".

## aws-emulator gaps

Not run yet: `make e2e XRD=certificate` needs `provider-aws-acm` and `provider-aws-route53` installed
(`hack/crossplane/providers.yaml`) and `acm`, `route53` in the ClusterProviderConfig's endpoint services.

- aws-emulator implements the ACM and Route53 APIs it has models for, but it cannot resolve public DNS. Whether it
  ever moves a DNS-validated certificate to `ISSUED` is unknown, so e2e sets `aws.waitForValidation: false` and
  asserts the certificate, its tags and the validation record, not issuance.
- It does not evaluate IAM: the Route53 record-name/type conditions are checked only by `make iam-check`.
- GCP has no emulator: render tests only.
