# Cache: common fields at the root, per-cloud overrides — design for approval

Status: **approved 2026-12-12** with the answers under "Decisions".

## Intent

An app team writes one Cache that works on either cloud, using the same words for the same
idea (`engine: redis`, `engineVersion: "7.2"`, `replicas: 1`). The platform maps those to
each cloud's own values (`"7.2"` on AWS, `REDIS_7_2` on GCP). When a team needs something the
mapping doesn't know yet, such as a new GCP version, it sets the cloud's own field
(`gcp.redis.redisVersion: REDIS_8_0`). That field wins, so nobody has to wait for a registry
release.

## Reference modules

| Cloud | Module | Notes |
|-------|--------|-------|
| aws | `terraform-aws-modules/elasticache/aws` 1.11.2 (unchanged) | one module, `engine` picks the product |
| gcp | `terraform-google-modules/memorystore/google` 16.4.1 (~5M downloads) | one module per product: root (Memorystore for Redis), `redis-cluster`, `valkey`, `memcache` |

provider-gcp v3.2.0 has namespaced MRs for all four: `redis.gcp.m.upbound.io` `Instance` and
`Cluster`, `memcache` `Instance`, and `memorystore` `Instance` (Valkey).

### Which GCP product (derived, not a field)

| `engine` | `clusterMode` | GCP product (submodule) | MR |
|----------|---------------|------------------------|----|
| redis | false | Memorystore for Redis (root module) | `redis` `Instance` |
| redis | true | Memorystore for Redis Cluster (`redis-cluster`) | `redis` `Cluster` |
| valkey | false/true | Memorystore for Valkey (`valkey`), `mode: CLUSTER_DISABLED`/`CLUSTER` | `memorystore` `Instance` |
| memcached | — | Memorystore for Memcached (`memcache`) | `memcache` `Instance` |

Because the GCP products have different inputs (`replica_count` means total replicas on
Redis but replicas per shard on Cluster/Valkey; each product has its own TLS enum), the GCP
block has **one sub-block per product**, each holding that module's inputs:
`spec.gcp.{redis, redisCluster, valkey, memcache}`. CEL rejects a sub-block that doesn't
match `engine`/`clusterMode`.

## Precedence

For every mapped field: **cloud field set explicitly > root field, mapped > module default.**

- Unset root field + unset cloud field → the module's default, as today. Defaults may differ by
  cloud. For example, TLS defaults on for AWS and GCP Redis but off for GCP Cluster/Valkey. The
  baseline Guardrail locks it.
- Root and cloud field both set and different → the cloud field wins. No error, because this
  is the escape hatch.
- **Guardrails.** A lock on a root field also binds its cloud fields. With
  `locked: { transitEncryption: true }`:
  - `aws.transitEncryptionEnabled: false` is rejected;
  - `gcp.valkey.transitEncryptionMode: TRANSIT_ENCRYPTION_DISABLED` is rejected;
  - the message names both paths.

  The function maps the locked root value to each cloud value and compares. Locks on cloud
  paths (`aws.transitEncryptionMode`) keep working as today.

## Root fields — the mapping

`—` = not applicable on that product. **reject** = setting the root field on that product is
an `InvalidSpec` error naming the field. Unset is always fine.

### `region` (string, required)

| AWS | GCP (all products) | Override |
|-----|--------------------|----------|
| `region` | `region` (valkey: `location`) | `aws.region`, `gcp.<product>.region` |

`spec.aws.region` stops being required.

### `engine` (`redis` \| `valkey` \| `memcached`, default `redis`)

| AWS | GCP | Override |
|-----|-----|----------|
| `engine` (same values) | picks the product (table above) | `aws.engine` (AWS only; the GCP product follows the root `engine`) |

### `engineVersion` (string, `"MAJOR.MINOR"`)

The mapping is a **rule plus a short exceptions table**, so the GCP versions that follow the
naming pattern (e.g. `REDIS_8_0` when Google ships it) work with no registry change.

| engine | AWS `engine_version` | GCP |
|--------|----------------------|-----|
| redis | as-is (`"7.1"` → `7.1`) | Redis: `redis_version: REDIS_<MAJ>_<MIN>` (`"7.2"` → `REDIS_7_2`). Exceptions: `"6.x"`/`"6.2"` → `REDIS_6_X`. Cluster: **reject**, because GCP Redis Cluster has no version field. |
| valkey | as-is (`"8.0"` → `8.0`) | `engine_version: VALKEY_<MAJ>_<MIN>` (`"8.0"` → `VALKEY_8_0`) |
| memcached | exceptions: `"1.6"` → `1.6.22`; full versions (`"1.6.22"`) as-is | `memcache_version`: `"1.5"` → `MEMCACHE_1_5`, `"1.6"`/`"1.6.x"` → `MEMCACHE_1_6_15` |

| Override |
|----------|
| `aws.engineVersion`, `gcp.redis.redisVersion`, `gcp.valkey.engineVersion`, `gcp.memcache.memcacheVersion` |

### `transitEncryption` (bool)

| AWS | GCP Redis | GCP Cluster | GCP Valkey | GCP Memcache |
|-----|-----------|-------------|------------|--------------|
| `transit_encryption_enabled` | `transit_encryption_mode`: `SERVER_AUTHENTICATION` / `DISABLED` | `TRANSIT_ENCRYPTION_MODE_SERVER_AUTHENTICATION` / `TRANSIT_ENCRYPTION_MODE_DISABLED` | `SERVER_AUTHENTICATION` / `TRANSIT_ENCRYPTION_DISABLED` | `true` → **reject** (no TLS); `false` fine |

| Override |
|----------|
| `aws.transitEncryptionEnabled` (+ `aws.transitEncryptionMode`, AWS only), `gcp.<product>.transitEncryptionMode` |

### `highAvailability` (bool): survives losing a zone

| AWS | GCP Redis | GCP Cluster / Valkey | GCP Memcache |
|-----|-----------|----------------------|--------------|
| `multi_az_enabled` + `automatic_failover_enabled`; needs `replicas ≥ 1` (CEL) | `tier`: `STANDARD_HA` / `BASIC` | `zone_distribution_config_mode`: `MULTI_ZONE` / `SINGLE_ZONE` | — (nodes spread across zones by default) |

| Override |
|----------|
| `aws.multiAzEnabled`, `aws.automaticFailoverEnabled`, `gcp.redis.tier`, `gcp.<cluster/valkey>.zoneDistributionConfigMode` |

### `replicas` (int): read replicas, per shard when `clusterMode`

| AWS | GCP Redis | GCP Cluster / Valkey | Memcache |
|-----|-----------|----------------------|----------|
| non-cluster: `num_cache_clusters = replicas + 1`; cluster: `replicas_per_node_group` | `replica_count`, and `read_replicas_mode: READ_REPLICAS_ENABLED` when > 0 (needs `STANDARD_HA`, so `replicas > 0` sets it) | `replica_count` | **reject** (AWS memcached too: nodes aren't replicas) |

| Override |
|----------|
| `aws.numCacheClusters`, `aws.replicasPerNodeGroup`, `gcp.<product>.replicaCount`, `gcp.redis.readReplicasMode` |

### `clusterMode` (bool, default false): sharded

| AWS | GCP | Override |
|-----|-----|----------|
| `cluster_mode_enabled` | Redis → Cluster product; Valkey → `mode: CLUSTER`; Memcache → **reject** | `aws.clusterModeEnabled`, `gcp.valkey.mode` (the Redis product can't be overridden: it follows `clusterMode`) |

### `shards` (int, needs `clusterMode`)

| AWS | GCP Cluster / Valkey | Override |
|-----|----------------------|----------|
| `num_node_groups` | `shard_count` | `aws.numNodeGroups`, `gcp.<cluster/valkey>.shardCount` |

### `parameters` (map[string]string): engine settings, e.g. `maxmemory-policy: allkeys-lru`

| AWS | GCP Redis / Cluster | GCP Valkey | GCP Memcache |
|-----|---------------------|------------|--------------|
| a parameter group is created automatically (`createParameterGroup`, family derived: `redis7`, `valkey8`, `memcached1.6`), `parameters` as `{name, value}` list | `redis_configs` | `engine_configs` | `params` |

Overrides merge per key and the cloud key wins: `aws.parameters` / `aws.parameterGroupFamily`,
`gcp.<product>.redisConfigs` / `engineConfigs` / `params`. Cluster and Valkey accept only
some keys; GCP rejects others when the MR is applied.

### `maintenanceWindow` (`{day: monday…sunday, startTime: "HH:MM"}`, UTC, one hour)

| AWS | GCP Redis / Memcache | GCP Cluster | GCP Valkey |
|-----|----------------------|-------------|------------|
| `maintenance_window: "sun:05:00-sun:06:00"` | `maintenance_policy {day: SUNDAY, start_time {hours, minutes}}` (memcache also `duration: 3600s`) | `weekly_maintenance_window {day_of_the_week, hours, minutes}` | `weekly_maintenance_window [{day_of_week, start_time_hour…}]` |

| Override |
|----------|
| `aws.maintenanceWindow`, `gcp.<product>.maintenancePolicy` / `weeklyMaintenanceWindow` |

### `networkRef` (`{name, subnets}`): a NetworkLookup in the namespace

Moves from `aws.networkRef` to the root.

| AWS | GCP | Override |
|-----|-----|----------|
| VPC id + subnets of a tier (as today) | the network the lookup found → `authorized_network` (Redis, Memcache), `network` (Cluster: list; Valkey) | `aws.vpcId`/`subnetIds`, `gcp.<product>.authorizedNetwork`/`network` |

GCP needs **NetworkLookup on GCP**: find one VPC network by name in the provider's project
(or a Shared VPC host), and publish `networkId`, `networkSelfLink`, the subnets. It is a small data source,
built with this change.

### Already shared, now mapped for GCP

| Field | GCP |
|-------|-----|
| `name` | instance/cluster id (`name`; Valkey `instance_id`, 4–63 chars) |
| `tags` | `labels`, with the org tags as labels; their keys are valid GCP label keys |
| `deletionPolicy` | Cluster/Valkey: `deletion_protection_enabled = (Retain)`; Redis/Memcache have no protection flag, so the management policies protect, as on AWS |

### Status (proposed): common outputs, so apps read one path on either cloud

`status.endpoint {address, port}` and `status.readerEndpoint {address, port}` are filled from:

| Cloud | Source |
|-------|--------|
| AWS | primary/reader/configuration endpoint |
| GCP Redis | `host`/`port`, `read_endpoint` |
| GCP Cluster/Valkey | discovery endpoint |
| GCP Memcache | discovery endpoint |

`status.aws` / `status.gcp` keep each module's full outputs.

## Stays per cloud (not mapped)

| Concept | Why |
|---------|-----|
| size (`aws.nodeType`; `gcp.redis.memorySizeGb`, `gcp.redisCluster.nodeType`, `gcp.valkey.nodeType`, `gcp.memcache.cpuCount`/`memorySizeMb`/`nodeCount`) | no honest common unit; t-shirt sizes could come later |
| auth | AWS: a token you supply (`authTokenSecretRef`). GCP: Google generates it (`auth_enabled`), or IAM auth (`authorization_mode`) |
| encryption keys (`aws.kmsKeyArn`, `gcp.*.kmsKey`/`customerManagedKey`) | different key systems; GCP is always encrypted at rest, AWS `atRestEncryptionEnabled` stays aws-only |
| backups / persistence (`aws.snapshot*`, `gcp.redis.persistenceConfig`, `gcp.valkey.automatedBackupConfig`) | different models: AWS snapshots, GCP RDB/AOF persistence; only Valkey has scheduled backups |
| AWS: port, security group, subnet/log groups, global datastores, users; GCP: connect mode, reserved IP ranges, zones, service connection policies, cross-region replication | one cloud only |

GCP inputs not modelled: `project_id` (the provider's project, like the AWS account),
`enable_apis` (the platform enables APIs, not an XR). Every other input of the four GCP
modules goes in its sub-block, recorded in `reference.yaml` as today.

## What changes for current users (v1alpha1)

| Before | After |
|--------|-------|
| `aws.region`, `aws.engine`, `aws.engineVersion`, `aws.networkRef` | root `region`, `engine`, `engineVersion`, `networkRef`. The aws fields stay as overrides, except `networkRef`, which only lives at the root. |
| baseline Guardrail `aws.transitEncryptionEnabled: true` | `transitEncryption: true`. `aws.atRestEncryptionEnabled` stays. |
| `status.aws.replicationGroupPrimaryEndpointAddress` | still there; `status.endpoint.address` is the portable one |

## Testing

| Cloud | Coverage |
|-------|----------|
| AWS | e2e as today, plus render tests for every root mapping and for override precedence |
| GCP | render tests only (no GCP emulator): each product, each mapping, override wins, Guardrail lock binds overrides, rejects |

`make e2e` stays AWS-only. Installing provider-gcp locally is optional (CRDs only), so
examples can be server-side dry-run validated.

## Decisions (2026-12-12)

1. GCP Redis Cluster: `engineVersion` is rejected (no version field there).
2. `replicas > 0` on GCP Redis forces `STANDARD_HA`.
3. `status.endpoint` / `status.readerEndpoint` are added.
4. GCP network lookup is the **same NetworkLookup XRD** with a `gcp` block (`name`, optional
   `project`), so `networkRef` works on both clouds. Implementation note: Compute networks have
   no labels, so the lookup is by name only; outputs follow `terraform-google-modules/network`
   (`networkId`, `projectId`, `subnets*`). The function calls the Compute REST API with `google-auth`, not the full client
   library.
