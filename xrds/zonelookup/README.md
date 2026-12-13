# ZoneLookup

A read-only lookup of an existing DNS zone: one Route53 hosted zone (AWS) or one Cloud DNS managed
zone (GCP). It publishes the zone's id, domain, name servers and visibility. It creates nothing;
zones stay owned by whoever manages the domain (usually the platform team).

[`DnsRecord`](../dnsrecord/README.md) takes its zone from it with `zoneRef: { name: <lookup> }`. You
declare the zone once per namespace instead of copying zone ids into every record.

## Minimal example

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: ZoneLookup
metadata:
  name: public
  namespace: default
spec:
  provider: aws
  aws:
    name: example.com
```

```bash
kubectl --context orbstack get zonelookups -n default
# NAME     PROVIDER   FOUND   MESSAGE
# public   aws        true    Found example.com (Z0123456789ABCDEFGHIJ)
```

## How it finds the zone (AWS)

Like Terraform's `data "aws_route53_zone"`, which is what `terraform-aws-modules/route53` runs with
`create_zone = false`: by `name`, `zoneId` and/or `tags`, narrowed by `privateZone` and `vpcId`.
Every field you set must match the same zone, and exactly one zone must match. A public and a
private zone often share a name: `privateZone` (default `false` when searching by name or tags,
`true` with `vpcId`) picks one.

## How it finds the zone (GCP)

By managed zone `name` and/or `dnsName`, narrowed by `visibility`, in `project` (default: the
registry setting `gcpProject`).

## What gets created

Nothing. It is a data source.

## Guardrails

None suggested for the lookup itself. To keep a namespace's records in its own zone, lock
`aws.zoneId` / `gcp.managedZone` on `DnsRecord` per namespace (see its USAGE.md, "Baseline Guardrail").

## Dependencies

None. The function needs read access to Route53 / Cloud DNS; see [IAM.md](IAM.md).

See [USAGE.md](USAGE.md), [IAM.md](IAM.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
