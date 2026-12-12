# Cache

A managed in-memory cache: Redis OSS, Valkey or Memcached, on AWS (ElastiCache) or GCP
(Memorystore). App teams give a name, a region, an engine and the network to run in. The
platform's Guardrails decide the security settings, and the composition builds every resource
the cache needs.

Settings that mean the same thing on both clouds sit at the root of the spec (`engine`,
`engineVersion`, `replicas`, `transitEncryption` …), so one spec works on either cloud. The
platform maps them to each cloud's values: `engineVersion: "7.2"` becomes `7.2` on AWS and
`REDIS_7_2` on GCP. The cloud block (`aws:`, `gcp:`) holds everything else, and a field set
there wins over the root field it maps from. Use that when the mapping doesn't know a value
yet, e.g. `gcp.redis.redisVersion: REDIS_8_0`.

## Minimal example

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: NetworkLookup            # finds the network once per namespace; see xrds/networklookup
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
  region: us-east-1
  networkRef: { name: main }
  aws:
    nodeType: cache.t4g.micro
```

On AWS the result is a single-node Redis replication group, encrypted at rest and in transit.
It sits in the VPC's elasticache subnets (or its private subnets if it has none) and gets its
own security group, which opens no ports until you add `aws.securityGroupRules`.

The same cache on GCP: `provider: gcp`, a GCP region, a `provider: gcp` NetworkLookup, and
`gcp: { redis: { memorySizeGb: 1 } }`. That builds a Memorystore for Redis `STANDARD_HA`
instance with TLS, authorized on the network.

Apps read the Secret `cache-<metadata.name>` (`CACHE_HOST`, `CACHE_PORT`, `CACHE_URL`,
`CACHE_AUTH_TOKEN`, …), the same keys on either cloud; see USAGE.md "Connection Secret".
`status.endpoint` has the address too.

## What gets created

| Cloud | Reference module | Resources |
|-------|------------------|-----------|
| aws | `terraform-aws-modules/elasticache/aws@1.11.2`, root module: 62 inputs under `spec.aws`, 6 not modelled | `ReplicationGroup` (default), or a standalone `Cluster` (`engine: memcached`, or `createReplicationGroup: false`); `GlobalReplicationGroup` (`createPrimaryGlobalReplicationGroup`); a member `Cluster` (`createCluster` with a replication group); `SubnetGroup`; `ParameterGroup` (`spec.parameters` or `createParameterGroup`); `ec2 SecurityGroup` with one `SecurityGroupIngressRule`/`EgressRule` per `securityGroupRules` key; one `cloudwatchlogs Group` per `logDeliveryConfiguration` key with `destinationType: cloudwatch-logs` and `createCloudwatchLogGroup` (default true), Redis/Valkey only |
| gcp | `terraform-google-modules/memorystore/google@16.4.1`, one sub-block per product: Redis 19, Redis Cluster 17, Valkey 26, Memcached 10 inputs | one product, picked by `engine` and `clusterMode`: redis → `redis Instance` (`gcp.redis`); redis + clusterMode → `redis Cluster` (`gcp.redisCluster`); valkey → `memorystore Instance` (`gcp.valkey`); memcached → `memcache Instance` (`gcp.memcache`). Redis Cluster and Valkey also get one `networkconnectivity ServiceConnectionPolicy` per `serviceConnectionPolicies` key |

[reference.yaml](reference.yaml) lists every module input and why the few that aren't fields
aren't. As in the modules, each resource is created only when the fields that drive it say
so, and dependants wait for the IDs of what they use.

## Guardrails

Policy comes from `Guardrail` resources that the platform team deploys. A suggested baseline
is in [examples/guardrail-baseline.yaml](examples/guardrail-baseline.yaml); it is not
installed by default. In plain words it:

- always uses TLS in transit, on every cloud. The lock is on the root `transitEncryption`, so
  it also binds `aws.transitEncryptionEnabled` and `gcp.<product>.transitEncryptionMode`;
- always requires clients to authenticate (`auth`): on AWS the cache must name an AUTH token
  (`aws.authTokenSecretRef`) or RBAC user groups (`aws.userGroupIds`); GCP Redis gets AUTH,
  Redis Cluster and Valkey IAM auth;
- always survives losing a zone (`highAvailability`): multi-AZ with automatic failover and one
  replica on AWS, `STANDARD_HA` / multi-zone with one replica on GCP;
- always encrypts AWS caches at rest (GCP always does), and gives each its own security group;
- rejects `aws.transitEncryptionMode: preferred` (still accepts plaintext) and end-of-life
  `engineVersion`s 2.8 to 5.0;
- by default, patches on Sundays 06:00 UTC and applies pending updates in that window
  (`applyUpdatesInMaintenanceWindow`), keeps 7 days of snapshots on AWS and RDB snapshots every
  12 hours on GCP Redis; a team can choose another window or retention;
- allows `Retain` or `Delete`, not `Force`;
- optionally (commented out, fill in your keys): encrypts at rest with your customer-managed key
  per cloud (`encryptionKey`).

GCP Memcached has neither TLS nor AUTH, so the baseline rejects it. To allow one, add an
exception that ignores `transitEncryption` and `auth`, and have that cache set both to `false`.

## Dependencies

`spec.networkRef.name` names a [NetworkLookup](../networklookup/README.md) in the same
namespace, for the same cloud. On AWS the cache uses its VPC and the subnets of one tier; on
GCP, its network. Until the lookup is Ready, a new cache composes nothing and says what it is
waiting for. A live cache keeps its resources if the lookup goes away. Instead of `networkRef`
you can set the cloud's own fields: `aws.vpcId` and `aws.subnetIds`, or
`gcp.<product>.authorizedNetwork` / `network`.

GCP needs the registry setting `gcpProject` (chart value `gcp.project`) for Valkey and for
NetworkLookup.

See [USAGE.md](USAGE.md), [IAM.md](IAM.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
