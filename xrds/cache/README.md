# Cache

A managed in-memory cache: Redis OSS, Valkey or Memcached. App teams give a name, a node
type and the network to run in. The platform's Guardrails decide the security settings
(encryption, TLS mode, security group), and the composition builds every resource the
cache needs. On AWS this is ElastiCache.

## Minimal example

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: NetworkLookup            # finds the VPC once per namespace; see xrds/networklookup
metadata: { name: main, namespace: my-team }
spec:
  provider: aws
  aws: { region: us-east-1, vpcTags: { Name: main } }
---
apiVersion: platform.zcentric.com/v1alpha1
kind: Cache
metadata: { name: sessions, namespace: my-team }
spec:
  name: my-team-sessions
  provider: aws
  aws:
    region: us-east-1
    nodeType: cache.t4g.micro
    networkRef: { name: main }
```

The result is a single-node Redis replication group, encrypted at rest and in transit. It
sits in the VPC's elasticache subnets (or its private subnets if it has none) and gets its
own security group, which opens no ports until you add `securityGroupRules`. Connect to
`status.aws.replicationGroupPrimaryEndpointAddress`.

## What gets created

The XRD models `terraform-aws-modules/elasticache/aws@1.11.2`, root module only (see
[reference.yaml](reference.yaml)). 62 of the module's inputs are fields under `spec.aws`;
6 are not, and USAGE.md gives the reason for each. As in the module, each resource is
created only when the fields that drive it say so.

| Cloud | Resources |
|-------|-----------|
| aws | `ReplicationGroup` (default), or a standalone `Cluster` (`createReplicationGroup: false`, Memcached); `GlobalReplicationGroup` (`createPrimaryGlobalReplicationGroup`); a member `Cluster` (`createCluster` with a replication group); `SubnetGroup`; `ParameterGroup` (`createParameterGroup`); `ec2 SecurityGroup` with one `SecurityGroupIngressRule`/`EgressRule` per `securityGroupRules` key; one `cloudwatchlogs Group` per `logDeliveryConfiguration` key with `destinationType: cloudwatch-logs` and `createCloudwatchLogGroup` (default true), Redis/Valkey only |

The supporting resources are created first. The replication group or cluster waits for
their IDs.

## Guardrails

Policy comes from `Guardrail` resources that the platform team deploys. A suggested baseline
is in [examples/guardrail-baseline.yaml](examples/guardrail-baseline.yaml); it is not
installed by default. In plain words it:

- always encrypts the cache at rest and in transit;
- always gives the cache its own security group;
- rejects `transitEncryptionMode: preferred`, which still accepts plaintext connections;
- turns on automatic minor upgrades and 7 days of snapshots, unless the team chooses otherwise;
- allows `Retain` or `Delete`, not `Force`.

## Dependencies

The cache uses `spec.aws.networkRef.name`, a [NetworkLookup](../networklookup/README.md) in
the same namespace. It needs that lookup's VPC id and the subnets of one tier. Until the
lookup is Ready, a new cache composes nothing and says what it is waiting for. A live cache
keeps its resources if the lookup goes away. Instead of `networkRef` you can set
`vpcId` and `subnetIds` yourself.

See [USAGE.md](USAGE.md), [IAM.md](IAM.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
