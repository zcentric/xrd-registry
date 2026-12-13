# DnsRecord

One DNS record set (a name and a type, e.g. `api.example.com A`) in an existing zone: a Route53
record on AWS, a Cloud DNS record set on GCP. The zone comes from a
[`ZoneLookup`](../zonelookup/README.md) in the same namespace (`spec.zoneRef`), so app charts never
carry zone ids.

## Minimal example

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: DnsRecord
metadata:
  name: api
  namespace: default
spec:
  name: example-api
  provider: aws
  zoneRef:
    name: public                     # a ZoneLookup in this namespace (example.com)
  recordName: api                    # -> api.example.com
  type: A
  records:
  - 203.0.113.10
  aws: {}
```

## Resources composed

| Cloud | Resource | When |
|-------|----------|------|
| aws | `Record` (`route53.aws.m.upbound.io`) | always |
| gcp | `RecordSet` (`dns.gcp.m.upbound.io`) | always |
| both | connection Secret `dnsrecord-<metadata.name>` (`DNSRECORD_FQDN`) | once the full name is known |

Modelled on `terraform-aws-modules/route53/aws` 6.5.1 (one entry of `records`, `create_zone = false`)
and `terraform-google-modules/cloud-dns/google` 7.2.1 (one entry of `recordsets`); see
[reference.yaml](reference.yaml). One XR is one record set: each app owns its own names, and
Guardrails and `deletionPolicy` apply per record.

## Suggested baseline Guardrail

[examples/guardrail-baseline.yaml](examples/guardrail-baseline.yaml) is a suggestion for the platform
team, not installed by the chart. In plain words: records never take over an existing record
(`aws.allowOverwrite` locked `false`), NS and SOA records are forbidden (zone delegation stays with
the zone's owner), TTL defaults to 300 seconds, and records are `Retain`ed unless set to `Delete`
(`Force` is not allowed).

## Dependencies

A `ZoneLookup` named by `spec.zoneRef`, unless the zone is named in `aws.zoneId` / `gcp.managedZone`.
While the lookup is missing or not ready the XR composes nothing (first creation) or keeps the
record it has, and says `Waiting for ZoneLookup <name>: …`.

See [USAGE.md](USAGE.md), [IAM.md](IAM.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
