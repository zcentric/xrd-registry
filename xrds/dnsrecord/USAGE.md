# DnsRecord — Usage

## Shared fields

| Field | Required | Default | Description |
|-------|----------|---------|-------------|
| `spec.name` | yes | | Names the composed resource (records have no name of their own: the DNS name is `recordName`). Lowercase, digits and `-`, 3–63 characters. Immutable. |
| `spec.provider` | yes | | `aws` or `gcp`. Immutable. Needs the matching `spec.aws` / `spec.gcp` block (may be `{}`). |
| `spec.zoneRef.name` | yes, unless `aws.zoneId` / `gcp.managedZone` | | A [ZoneLookup](../zonelookup/USAGE.md) in this namespace: the zone. Immutable. |
| `spec.recordName` | yes | | DNS name, see [Record names](#record-names). Immutable. |
| `spec.type` | yes | | `A`, `AAAA`, `CAA`, `CNAME`, `MX`, `TXT`, `SRV`, … (`ALIAS`, `DNSKEY`, `IPSECKEY` GCP only). Immutable. |
| `spec.ttl` | no | `300` | Seconds. Ignored for AWS alias records. |
| `spec.records` | yes, unless `aws.alias` / `gcp.routingPolicy` | | Values, e.g. `[203.0.113.10]`, `["10 mail.example.com."]`. |
| `spec.tags` | no | `{}` | Accepted, but DNS records carry no tags or labels on either cloud. `managed-by`, `xr-namespace`, `xr-name` are rejected. |
| `spec.deletionPolicy` | no | Guardrail default, else `Retain` | See [Deletion](#deletion). |
| `spec.writeConnectionSecretToRef.name` | no | `dnsrecord-<metadata.name>` | See [Connection Secret](#connection-secret). |

`type`, `ttl` and `records` fill `aws.*` / `gcp.*` fields of the same name; a cloud field you set
wins. TXT values: the AWS provider adds the quotes; on GCP quote values containing spaces yourself
(`'"v=spf1 include:_spf.google.com ~all"'`).

## Record names

`spec.recordName` against the zone's domain (`example.com`):

| `recordName` | Record |
|--------------|--------|
| `api`, `a.b`, `_dmarc`, `*` | relative: `api.example.com`, `a.b.example.com`, … |
| `""` or `@` | the zone apex, `example.com` |
| `api.example.com` | already ends in the zone's domain: taken as is |
| `api.example.com.` | trailing dot: absolute, taken as is |
| `api.other.com.` | rejected: not in the zone |

The module fields win over it: `aws.fullName` (as is), `aws.name` (relative, `<name>.<zone>`),
`gcp.name` (relative, `""` = apex). With the zone named by `aws.zoneId` only (no `zoneRef`) the
zone's domain is unknown: a relative name is sent as is and Route53 appends the zone's name. On GCP
with `gcp.managedZone`, set `gcp.domain` too (or use an absolute `recordName`).

`status.fqdn` is the full name without a trailing dot; Cloud DNS stores it with one
(`status.gcp.name`).

## `spec.aws`

One entry of `terraform-aws-modules/route53/aws@6.5.1` `records`, camelCased, in the zone the module would
look up with `create_zone = false`. Unset fields are left to Route53.

| Field | Type | Default | Module variable | Description |
|-------|------|---------|-----------------|-------------|
| `zoneId` | string | the ZoneLookup's `zoneId` | (`local.zone_id`) | hosted zone; wins over `zoneRef` |
| `name` | string | from `recordName` | `records.name` | relative name, `<name>.<zone>` |
| `fullName` | string | — | `records.full_name` | full name, as is |
| `type` | string | `spec.type` | `records.type` | record type |
| `ttl` | number | `spec.ttl`, else 300 | `records.ttl` | not sent for alias records |
| `records` | []string | `spec.records` | `records.records` | values; not with `alias` |
| `alias` | object | — | `records.alias` | `name`, `zoneId` (`self` = this zone), `evaluateTargetHealth` (default `false`) |
| `allowOverwrite` | boolean | provider: `false` | `records.allow_overwrite` | take over an existing record of the same name and type |
| `setIdentifier` | string | — | `records.set_identifier` | required with a routing policy |
| `healthCheckId` | string | — | `records.health_check_id` | Route53 health check |
| `multivalueAnswerRoutingPolicy` | boolean | — | `records.multivalue_answer_routing_policy` | |
| `cidrRoutingPolicy` | object | — | `records.cidr_routing_policy` | `collectionId`, `locationName` |
| `failoverRoutingPolicy` | object | — | `records.failover_routing_policy` | `type`: `PRIMARY` / `SECONDARY` |
| `geolocationRoutingPolicy` | object | — | `records.geolocation_routing_policy` | `continent`, `country`, `subdivision` |
| `geoproximityRoutingPolicy` | object | — | `records.geoproximity_routing_policy` | `awsRegion`, `bias`, `coordinates[{latitude, longitude}]`, `localZoneGroup` |
| `latencyRoutingPolicy` | object | — | `records.latency_routing_policy` | `region` |
| `weightedRoutingPolicy` | object | — | `records.weighted_routing_policy` | `weight` |

Not available: `create`, `create_zone` (a DnsRecord never creates its zone), the zone lookup inputs
`name`, `private_zone`, `vpc_id` (a [ZoneLookup](../zonelookup/USAGE.md) does that lookup), the
zone-creation and DNSSEC inputs (`comment`, `delegation_set_id`, `enable_accelerated_recovery`,
`force_destroy`, `ignore_vpc`, `vpc`, `vpc_association_authorizations`, `enable_dnssec`,
`create_dnssec_kms_key`, `dnssec_*`), `tags` (records cannot be tagged), `timeouts` and
`records.timeouts` (Terraform only).

## `spec.gcp`

One entry of `terraform-google-modules/cloud-dns/google@7.2.1` `recordsets`, plus the module's zone inputs.

| Field | Type | Default | Module variable | Description |
|-------|------|---------|-----------------|-------------|
| `managedZone` | string | the ZoneLookup's `managedZone` | `name` | managed zone; wins over `zoneRef` |
| `domain` | string | the ZoneLookup's `dnsName` | `domain` | the zone's DNS name; needed with `managedZone` for relative names |
| `project` | string | the ZoneLookup's `project`, else setting `gcpProject` | `project_id` | |
| `name` | string | from `recordName` | `recordsets.name` | relative, `""` = apex |
| `type` | string | `spec.type` | `recordsets.type` | |
| `ttl` | number | `spec.ttl`, else 300 | `recordsets.ttl` | |
| `records` | []string | `spec.records` | `recordsets.records` | rrdatas |
| `routingPolicy` | object | — | `recordsets.routing_policy` | `wrr[{weight, records}]` or `geo[{location, records}]` |

Not available: the zone-creation inputs (`type`, `description`, `labels`, `force_destroy`,
`dnssec_config`, `default_key_specs_*`, `enable_logging`, `private_visibility_config_networks`,
`gke_clusters_list`, `target_network`, `target_name_server_addresses`, `service_namespace_url`) and
zone IAM (`iam_choice`, `role`, `member`, `members`): the zone belongs to its owner.

## Examples

### Minimal (AWS)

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

### Full (AWS): one of two weighted records

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: DnsRecord
metadata:
  name: api-blue
  namespace: default
spec:
  name: example-api-blue
  provider: aws
  zoneRef:
    name: public
  recordName: api.example.com        # already in the zone: taken as is
  type: A
  ttl: 60
  records:
  - 203.0.113.10
  - 203.0.113.11
  deletionPolicy: Delete
  writeConnectionSecretToRef:
    name: api-dns                    # default: dnsrecord-api-blue
  aws:
    setIdentifier: blue              # one of several weighted records named api.example.com
    weightedRoutingPolicy:
      weight: 90
    healthCheckId: 0f3a7c2e-1b4d-4e8a-9c6f-123456789abc
    allowOverwrite: false
```

An alias to a load balancer instead of values:

```yaml
spec:
  recordName: www
  type: A
  aws:
    alias:
      name: my-lb-1234567890.us-east-1.elb.amazonaws.com
      zoneId: Z35SXDOTRQ7X7K           # the load balancer's hosted zone
      evaluateTargetHealth: true
```

### Minimal (GCP)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: DnsRecord
metadata:
  name: api
  namespace: default
spec:
  name: example-api
  provider: gcp
  zoneRef:
    name: public                     # a ZoneLookup in this namespace (example.com.)
  recordName: api                    # -> api.example.com.
  type: A
  records:
  - 203.0.113.10
  gcp: {}
```

### Full (GCP): apex, zone named directly, weighted answers

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: DnsRecord
metadata:
  name: api
  namespace: default
spec:
  name: example-api
  provider: gcp
  recordName: "@"                    # the zone apex: example.com.
  type: A
  ttl: 60
  deletionPolicy: Delete
  gcp:
    managedZone: example-com         # zone named directly instead of a zoneRef
    domain: example.com.
    project: dns-host-proj
    routingPolicy:
      wrr:
      - weight: 90
        records: [203.0.113.10]
      - weight: 10
        records: [203.0.113.20]
```

### Helm

```yaml
# templates/dns.yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: DnsRecord
metadata:
  name: {{ .Release.Name }}
spec:
  name: {{ .Release.Name }}-{{ .Release.Namespace }}
  provider: aws
  zoneRef: { name: public }
  recordName: {{ .Values.hostname }}
  type: CNAME
  records: [{{ .Values.loadBalancerHostname }}]
  aws: {}
```

## Connection Secret

`dnsrecord-<metadata.name>` (or `spec.writeConnectionSecretToRef.name`), written once the full name is known:

| Key | Value |
|-----|-------|
| `DNSRECORD_FQDN` | full name without the trailing dot, `api.example.com` |

## Deletion

| `deletionPolicy` | While it exists | When the XR is deleted |
|------------------|-----------------|------------------------|
| `Delete` | — (records have no deletion protection) | deleted from the zone |
| `Retain` (default) | — | **left in the zone** |
| `Force` | — | same as `Delete` (nothing to bypass) |

To delete a `Retain` record: set `deletionPolicy: Delete`, wait until the XR is `SYNCED=True`, then
delete the XR. With Helm: `helm upgrade` with the new value, then `helm uninstall`. The suggested
baseline forbids `Force`.

## Status

| Field | Description |
|-------|-------------|
| `status.message` | Human-readable state / error |
| `status.fqdn` | full name, no trailing dot |
| `status.zoneId` | AWS hosted zone id; GCP `projects/<p>/managedZones/<zone>` |
| `status.aws.id`, `fqdn`, `name`, `type`, `zoneId` | the module's `records` output for this record |
| `status.gcp.id`, `name` (trailing dot), `type`, `managedZone`, `project` | the record set |
| `status.guardrails` | Guardrails applied and exceptions used |

## Baseline Guardrail

```yaml
# Suggested baseline for DnsRecord. A starting point for the platform team; not installed by the chart.
apiVersion: platform.zcentric.com/v1alpha1
kind: Guardrail
metadata:
  name: dnsrecord-baseline
spec:
  target:
    kind: DnsRecord
  locked:
    aws:
      # never take over a record someone else created (another team, Terraform, a certificate validation)
      allowOverwrite: false
  defaults:
    # five minutes: short enough to move an endpoint, long enough to keep resolver traffic down
    ttl: 300
  forbidden:
    # delegations (NS) and the zone's SOA belong to whoever owns the zone, not to app teams
    type: [NS, SOA]
    aws.type: [NS, SOA]
    gcp.type: [NS, SOA]
  deletionPolicy:
    allowed: [Retain, Delete]
    default: Retain
  exceptions: []
```

`type` is forbidden on the root and on both cloud fields because a cloud field wins over the root
one. Delegating a subdomain (an NS record) then needs an `exceptions` entry for that record. To keep
each namespace in its own zone, add per-namespace Guardrails (`namespaceSelector`) that lock `aws.zoneId` /
`gcp.managedZone`: locking `zoneRef.name` alone is not enough, because a cloud field wins over `zoneRef`.
