# NetworkLookup — Usage

## Spec

| Field | Required | Description |
|-------|----------|-------------|
| `spec.provider` | yes | `aws` or `gcp`. |
| `spec.aws.region` | yes | region to search |
| `spec.aws.vpcId` | one of | the VPC id |
| `spec.aws.vpcTags` | one of | tags the VPC must all carry, e.g. `{Name: prod}` |
| `spec.aws.subnetSuffixes.<tier>` | no | the Name-tag suffix of each tier. Defaults: `public`, `private`, `db` (database), `elasticache`, `intra`, `redshift`, `outpost` |

| `spec.gcp.name` | yes (gcp) | the VPC network's name |
| `spec.gcp.project` | no | project the network is in (a Shared VPC host). Default: the registry setting `gcpProject` (chart value `gcp.project`) |

On AWS set `vpcId`, `vpcTags`, or both (both must then match). No shared `name`, `tags` or
`deletionPolicy`, because it owns nothing.

## Examples

### Minimal

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: NetworkLookup
metadata:
  name: main
  namespace: default
spec:
  provider: aws
  aws:
    region: us-east-1
    vpcTags:
      Name: main
```

### Full

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: NetworkLookup
metadata:
  name: prod
  namespace: default
spec:
  provider: aws
  aws:
    region: us-east-1
    vpcId: vpc-0123456789abcdef0
    vpcTags:
      Environment: prod
    subnetSuffixes:        # only when your VPC names subnets differently from terraform-aws-modules/vpc
      database: database
      elasticache: cache
```

### Used by another XR

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Cache
metadata: { name: sessions, namespace: default }
spec:
  name: example-sessions
  provider: aws
  aws:
    region: us-east-1
    nodeType: cache.t4g.micro
    networkRef:
      name: main          # this NetworkLookup
      subnets: private    # tier; Cache default: elasticache if present, else private
```

### In a Helm chart

The lookup is usually a namespace-level object. Ship it in the platform's namespace chart,
or in an app chart guarded by a value, so two releases don't fight over it:

```yaml
{{- if .Values.network.create }}
apiVersion: platform.zcentric.com/v1alpha1
kind: NetworkLookup
metadata: { name: {{ .Values.network.name }} }
spec:
  provider: aws
  aws: {{- toYaml .Values.network.aws | nindent 4 }}
{{- end }}
```

## Status

| Field | Description |
|-------|-------------|
| `status.found` | `true` when exactly one VPC matched at `lastChecked` |
| `status.message` | `Found <vpc-id>`; `<n> VPCs match … need exactly one`; `lookup failed: …`; `lookup failed, keeping result from <time>: …` |
| `status.lastChecked` | time of the last successful query |
| `status.query` | the spec the result was looked up with. A spec change queries again straight away. |

`status.aws` takes the names of the `terraform-aws-modules/vpc` outputs, camelCased:

| Field | Module output |
|-------|---------------|
| `vpcId`, `vpcArn`, `vpcCidrBlock`, `vpcSecondaryCidrBlocks`, `vpcIpv6CidrBlock`, `vpcOwnerId`, `vpcInstanceTenancy`, `vpcEnableDnsSupport`, `vpcEnableDnsHostnames`, `vpcMainRouteTableId` | `vpc_*` |
| `defaultRouteTableId`, `defaultSecurityGroupId`, `defaultNetworkAclId` | `default_*` |
| `azs` | `azs` (AZs that have subnets) |
| `igwId`, `igwArn` | `igw_id`, `igw_arn` |
| `natgwIds`, `natPublicIps` | `natgw_ids`, `nat_public_ips` (available NAT gateways) |
| `subnets` | every subnet in the VPC |
| `<tier>Subnets`, `<tier>SubnetArns`, `<tier>SubnetsCidrBlocks`, `<tier>SubnetsIpv6CidrBlocks`, `<tier>RouteTableIds` for tier `public`, `private`, `database`, `elasticache`, `intra`, `redshift`, `outpost` | `<tier>_subnets`, `<tier>_subnet_arns`, … |
| `elasticacheSubnetGroupName`, `databaseSubnetGroupName` | the ElastiCache / RDS subnet group whose subnets are exactly that tier's (empty if none, or several) |

Subnets are listed in AZ order, then CIDR. A subnet with no route-table association reports
the main route table.

`status.gcp` takes the names of the `terraform-google-modules/network` outputs, camelCased:

| Field | Module output |
|-------|---------------|
| `networkName`, `networkId` (`projects/<p>/global/networks/<name>`), `networkSelfLink`, `projectId` | `network_name`, `network_id`, `network_self_link`, `project_id` |
| `subnetsNames`, `subnetsIds`, `subnetsIps`, `subnetsRegions`, `subnetsSelfLinks`, `subnetsPrivateAccess`, `subnetsSecondaryRanges` | `subnets_*`, one entry per subnet, in region then name order |

A `Cache` on GCP uses `networkId` (and `networkName`/`projectId` for Valkey).

## Deletion

Deleting a `NetworkLookup` deletes nothing in the cloud. XRs that reference it keep their
resources and last-known values, and report `Waiting for NetworkLookup <name>: not found`
until it is back.
