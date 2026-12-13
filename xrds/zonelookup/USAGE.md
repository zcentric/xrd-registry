# ZoneLookup — Usage

## Spec

| Field | Required | Description |
|-------|----------|-------------|
| `spec.provider` | yes | `aws` or `gcp` |
| `spec.aws.name` | one of name/zoneId/tags | zone domain, `example.com` (a trailing dot is fine; case is ignored) |
| `spec.aws.zoneId` | one of name/zoneId/tags | hosted zone id, `Z0123456789ABCDEFGHIJ` |
| `spec.aws.tags` | one of name/zoneId/tags | tags the zone must carry, all of them |
| `spec.aws.privateZone` | no | `false` (public) / `true` (private). Unset: `false` when searching by name or tags, either visibility with `zoneId`, `true` with `vpcId` |
| `spec.aws.vpcId` | no | only a private zone associated with this VPC |
| `spec.aws.region` | no | region the Route53 API is called in (Route53 is global); default `us-east-1` |
| `spec.gcp.name` | one of name/dnsName | managed zone name, `example-com` |
| `spec.gcp.dnsName` | one of name/dnsName | zone domain, `example.com` (a trailing dot is fine) |
| `spec.gcp.visibility` | no | `public` or `private`; unset matches both |
| `spec.gcp.project` | no | default: the registry setting `gcpProject` (chart value `gcp.project`) |

Every field you set must match the same zone; exactly one zone must match. The result is cached for
five minutes (`status.lastChecked`) unless the spec changes.

## Examples

### Minimal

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

### Full (a private zone)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: ZoneLookup
metadata:
  name: internal
  namespace: default
spec:
  provider: aws
  aws:
    region: us-east-1
    name: internal.example.com          # every field set must match the same zone
    privateZone: true
    vpcId: vpc-0123456789abcdef0
    tags:
      owner: platform
```

### GCP

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: ZoneLookup
metadata:
  name: public
  namespace: default
spec:
  provider: gcp
  gcp:
    dnsName: example.com
    visibility: public
    project: dns-host-proj              # default: the registry setting gcpProject
```

### Helm

Put the lookup next to the records that use it, in the app's chart or in a per-namespace platform chart:

```yaml
# templates/dns.yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: ZoneLookup
metadata: { name: public }
spec: { provider: aws, aws: { name: {{ .Values.domain }} } }
```

## Status

| Field | Description |
|-------|-------------|
| `status.found` | `true` when exactly one zone matched at `lastChecked`; the XR is Ready then |
| `status.message` | `Found <domain> (<id>)`, or why not (`0 public zones match name example.com; need exactly one`) |
| `status.lastChecked` | RFC 3339 time of the last successful query |
| `status.query` | the spec the published result was looked up with |
| `status.aws.zoneId`, `arn` | hosted zone id (without `/hostedzone/`) and ARN (module outputs `id`, `arn`) |
| `status.aws.name` | the zone's domain **without** the trailing dot, `example.com` (as Terraform's `name`) |
| `status.aws.nameServers` | delegation set name servers (module `name_servers`; empty for private zones) |
| `status.aws.privateZone`, `comment`, `resourceRecordSetCount`, `vpcIds` | as `data "aws_route53_zone"` |
| `status.gcp.managedZone` | managed zone name (`google_dns_managed_zone.name`) |
| `status.gcp.id` | `projects/<project>/managedZones/<name>` |
| `status.gcp.managedZoneId` | Google's numeric id |
| `status.gcp.dnsName` | the zone's domain **with** the trailing dot, `example.com.` (as Google and Terraform report it) |
| `status.gcp.nameServers`, `visibility`, `description`, `project` | as `data "google_dns_managed_zone"` |

Not published: the module's `primary_name_server` (it needs one more Route53 call per lookup; the
first of `nameServers` is usually it).
