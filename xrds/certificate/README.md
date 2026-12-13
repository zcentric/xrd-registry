# Certificate

A TLS certificate the cloud issues and renews: AWS Certificate Manager (ACM) on AWS, Certificate
Manager on GCP. App teams give the domain names and the DNS zone; the composition requests the
certificate, writes the DNS records that prove the domains are theirs, and (AWS) waits until the
certificate is issued. The Secret it writes says which certificate to attach to a load balancer,
CloudFront distribution or certificate map. The private key never leaves the cloud.

The settings that mean the same on both clouds sit at the root of the spec (`domainName`,
`subjectAlternativeNames`, `validationMethod`, `dnsZone`); the cloud block (`aws:`, `gcp:`) holds
every input of the reference, and a field set there wins over the root field it maps from.

## Minimal example

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Certificate
metadata: { name: web, namespace: my-team }
spec:
  name: my-team-web
  provider: aws
  domainName: app.example.com
  validationMethod: DNS
  dnsZone: Z0123456789ABCDEFGHIJ     # Route53 hosted zone of example.com
  aws:
    region: us-east-1
```

Attach `CERTIFICATE_ARN` from the Secret `certificate-web` to your load balancer (see USAGE.md).

## What gets created

| Cloud | Resources |
|-------|-----------|
| aws | `Certificate` (ACM), with DNS validation a Route53 `Record` per distinct domain (`*.example.com` shares `example.com`'s), and a `CertificateValidation` that is Ready once ACM issued the certificate |
| gcp | with DNS validation a `DnsAuthorization` per distinct domain and its `RecordSet` (Cloud DNS), then the `Certificate` (Certificate Manager, managed) |

AWS is modelled on `terraform-aws-modules/acm/aws@6.3.1`. GCP has no official Certificate Manager
module: the gcp block models the provider resources (`google_certificate_manager_certificate`,
`google_certificate_manager_dns_authorization`, `google_dns_record_set`) the way the AWS module pairs
ACM with Route53 (see [reference.yaml](reference.yaml)). AWS uses `provider-aws-acm` and
`provider-aws-route53`; GCP uses `provider-gcp-certificatemanager` and `provider-gcp-dns`. Not modelled:
imported certificates (AWS `certificateBody`/`privateKey`, GCP `selfManaged`): their private key would
have to be in the spec.

## Guardrails

The platform team decides policy by deploying `Guardrail` resources (see the root README). A
suggested baseline is in [examples/guardrail-baseline.yaml](examples/guardrail-baseline.yaml), not
installed by default. In plain words it: requires DNS validation, keeps certificate transparency
logging on and ACM certificates non-exportable, picks ECDSA P-256 keys unless the team chooses,
forbids 1024-bit RSA keys, and allows only `Retain` or `Delete`. It does not forbid wildcards: a
Guardrail matches exact values, not patterns (lock or forbid a `domainName` per exception instead).
USAGE.md quotes it with examples.

## Dependencies

A DNS zone for the validation records: a Route53 hosted zone (AWS) or a Cloud DNS managed zone
(GCP) the provider may write to, or create the records yourself (`aws.createRoute53Records: false`,
`gcp.createDnsRecords: false`) from `status.validationRecords`.

See [USAGE.md](USAGE.md), [IAM.md](IAM.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
