# Cache — Usage

## Shared fields

| Field | Required | Default | Description |
|-------|----------|---------|-------------|
| `spec.name` | yes | | Names the cache and its supporting resources. Lowercase, digits and `-`, at most 40 characters (the ElastiCache id limit). Immutable. |
| `spec.provider` | yes | | `aws` or `gcp`. Immutable. Needs the matching `spec.aws` / `spec.gcp` block (it may be `{}`). |
| `spec.encryptionKeyRef.name` | no | — | A [KeyLookup](../keylookup/USAGE.md) in this namespace: its key fills `encryptionKey.<cloud>` (if both are set they must be the same key). Waits, keeping what exists, while the lookup isn't ready. |
| `spec.encryptionKey.aws` / `.gcp` | no | — | Customer-managed key for data at rest; the cache uses its own cloud's entry. AWS: key ARN (not an alias) → `aws.atRestEncryptionEnabled` + `aws.kmsKeyArn`. GCP: `projects/…/locations/<region>/keyRings/…/cryptoKeys/…` → `gcp.redis.customerManagedKey` / `gcp.redisCluster.kmsKey` / `gcp.valkey.kmsKey`. Must be in the cache's region; rejected on Memcached. Usually locked by the platform's Guardrail. |
| `spec.tags` | no | `{}` | AWS tags / GCP labels on every resource. The platform sets `managed-by`, `xr-namespace` and `xr-name`; setting them yourself is rejected. |
| `spec.deletionPolicy` | no | Guardrail default, else `Retain` | See [Deletion](#deletion). |
| `spec.writeConnectionSecretToRef.name` | no | `cache-<metadata.name>` | Name of the Secret apps read. See [Connection Secret](#connection-secret). |

## Root fields: the same on every cloud

Each root field is mapped to the cloud's own fields. **A cloud field you set wins over the
root field it maps from**: that is how you use a value the mapping doesn't know yet (a new
GCP version, say) without waiting for a registry release. Root and cloud field both unset →
the module's default, which can differ per cloud.

| Field | AWS | GCP Redis (`gcp.redis`) | GCP Redis Cluster (`gcp.redisCluster`) | GCP Valkey (`gcp.valkey`) | GCP Memcached (`gcp.memcache`) |
|-------|-----|-----------|-------------------|------------|---------------|
| `region` (required) | `region` | `region` | `region` | `location` | `region` |
| `engine`: `redis` (default) \| `valkey` \| `memcached`; immutable | `engine`; memcached also `createReplicationGroup: false`, `createCluster: true` | picks the product: redis | redis + `clusterMode` | valkey | memcached |
| `engineVersion`: `"MAJOR.MINOR"` | `engineVersion` as-is; memcached `"1.6"` → `1.6.22` | `redisVersion: REDIS_<MAJ>_<MIN>`; `"6.x"`/`"6.2"` → `REDIS_6_X` | **rejected** (no version field) | `engineVersion: VALKEY_<MAJ>_<MIN>` | `memcacheVersion`: `"1.5"` → `MEMCACHE_1_5`, `"1.6"` → `MEMCACHE_1_6_15` |
| `transitEncryption` | `transitEncryptionEnabled` | `transitEncryptionMode` `SERVER_AUTHENTICATION` / `DISABLED` | `TRANSIT_ENCRYPTION_MODE_SERVER_AUTHENTICATION` / `TRANSIT_ENCRYPTION_MODE_DISABLED` | `SERVER_AUTHENTICATION` / `TRANSIT_ENCRYPTION_DISABLED` | `true` **rejected** (no TLS) |
| `highAvailability` | `multiAzEnabled` + `automaticFailoverEnabled`; one replica unless `replicas` (or `aws.numCacheClusters`) is set | `tier` `STANDARD_HA` / `BASIC` | `zoneDistributionConfigMode` `MULTI_ZONE` / `SINGLE_ZONE`; one replica unless `replicas` is set | same as Redis Cluster | ignored (nodes spread across zones) |
| `auth` | needs `aws.authTokenSecretRef` or `aws.userGroupIds` (`false` rejects them); memcached **rejected** | `authEnabled` (AUTH string in the connection Secret) | `authorizationMode` `AUTH_MODE_IAM_AUTH` / `AUTH_MODE_DISABLED` | `authorizationMode` `IAM_AUTH` / `AUTH_DISABLED` | `true` **rejected** |
| `replicas` | `numCacheClusters` = replicas + 1; with `clusterMode` `replicasPerNodeGroup`; memcached **rejected** | `replicaCount`; > 0 also `readReplicasMode: READ_REPLICAS_ENABLED` and `tier: STANDARD_HA` (`highAvailability: false` with replicas is rejected) | `replicaCount` (per shard) | `replicaCount` (per shard) | **rejected** |
| `clusterMode` (default false); immutable | `clusterModeEnabled` | — (picks Redis Cluster) | — | `mode` `CLUSTER` / `CLUSTER_DISABLED` | `true` **rejected** |
| `shards` (needs `clusterMode`) | `numNodeGroups` | — | `shardCount` | `shardCount` | — |
| `parameters`: map | a `ParameterGroup` is created; family from engine + version (`redis7`, `redis6.x`, `valkey8`, `memcached1.6`; needs `engineVersion` or `aws.parameterGroupFamily`); merged by name with `aws.parameters` | `redisConfigs` | `redisConfigs` | `engineConfigs` | `params` |
| `maintenanceWindow: {day, startTime: "HH:MM"}`, UTC, one hour | `maintenanceWindow: "sun:05:00-sun:06:00"` | `maintenancePolicy` | `weeklyMaintenanceWindow` | `weeklyMaintenanceWindow` | `maintenancePolicy`, duration 3600s |
| `applyUpdatesInMaintenanceWindow` (default false; needs `maintenanceWindow`) | `autoMinorVersionUpgrade: true` (not memcached), and pending service updates applied in the window (below) | newest maintenance version applied in the window (below) | same | same | ignored |
| `networkRef: {name, subnets}` | VPC + subnets of a tier (below) | `authorizedNetwork` | `network` | `network`, `networkProject` | `authorizedNetwork` |

`parameters` merge per key: a key set in the cloud field (`aws.parameters`, `gcp.redis.redisConfigs` …)
wins, the other keys from both are kept. GCP Redis Cluster and Valkey accept only some keys.

**Guardrails and root fields.** A Guardrail lock on a root field also binds the cloud fields it
maps to. With `locked: { transitEncryption: true }`, `aws.transitEncryptionEnabled: false` or
`gcp.valkey.transitEncryptionMode: TRANSIT_ENCRYPTION_DISABLED` is rejected, and the message
names both fields. The other way round, a lock on a cloud field rejects a root value that maps
to something else. A locked root value the product can't honour (`transitEncryption: true` on
GCP Memcached) is rejected too.

## Applying updates in the maintenance window

Not every patch reaches a cache on its own. On AWS, an ElastiCache service update marked
"Auto-update after due date: no" waits until someone applies it. On GCP, Memorystore applies
Google's scheduled maintenance in your window anyway, but newer self-service maintenance
versions wait. With `applyUpdatesInMaintenanceWindow: true`, the composition applies whatever
is pending while `maintenanceWindow` is open:

```yaml
spec:
  maintenanceWindow: { day: sunday, startTime: "05:00" }
  applyUpdatesInMaintenanceWindow: true
```

| Cloud / product | In the window |
|-----------------|---------------|
| AWS | every `available` service update not yet applied to this replication group (or standalone cluster) is applied (`BatchApplyUpdateAction`); `aws.autoMinorVersionUpgrade` is also turned on (not for memcached), unless you set it |
| GCP Redis, Redis Cluster, Valkey | the newest of the instance's available maintenance versions is set as `maintenanceVersion`; GCP starts it at once. It stays set after the window. A `gcp.valkey.maintenanceVersion` you set wins |
| GCP Memcached | ignored: there are no self-service maintenance versions (Google applies its scheduled maintenance in the window anyway) |

Crossplane re-checks the cache about every minute, so the first check lands early in the
one-hour window. If no reconcile happens during the window (Crossplane down for that hour),
the updates wait a week. What happened is in `status.maintenance`; an error there does not
stop the rest of the cache from being managed. On AWS the function applies the updates itself,
so its role needs [iam/function-policy.json](iam/function-policy.json) (IAM.md).

## Network

Choose one of these:

- **`networkRef: { name, subnets }`** (root): names a `NetworkLookup` in the same namespace,
  for the same cloud.
  - AWS: the lookup's VPC, and the subnets of the tier `subnets` names (`elasticache`,
    `private`, `database`, `intra`, `public`). Unset: `elasticache` when the VPC has those
    subnets, else `private`. Explicit `aws.vpcId` or `aws.subnetIds` override the lookup.
  - GCP: the lookup's network (`networkId`). Explicit `gcp.<product>.authorizedNetwork` /
    `network` / `networkProject` override it. `subnets` is ignored.
- **The cloud's own fields**: `aws.vpcId` + `aws.subnetIds`; or `aws.createSubnetGroup: false`
  + `aws.subnetGroupName` (and `aws.createSecurityGroup: false` + `aws.securityGroupIds`) to use
  groups that exist. GCP Redis and Memcached default to the project's `default` network
  without one; Redis Cluster and Valkey need a network.

## `spec.aws`

This block has every input of `terraform-aws-modules/elasticache/aws@1.11.2`, camelCased, with
the module's types and nesting. Defaults are the module's and apply when a field is unset. A
Guardrail `defaults` or `locked` value takes precedence over them. You may leave a locked field
unset or set it to the locked value; any other value is rejected.

These rules follow the module:

- Redis, Valkey and `clusterModeEnabled` are replication groups.
- With `multiAzEnabled` or `clusterModeEnabled`, automatic failover is forced on.
- In cluster mode, `cluster-enabled=yes` is added to the parameters.
- `securityGroupRules` ports default to the cache port: 6379, or 11211 for Memcached.
  `referencedSecurityGroupId: self` means the cache's own group.

`authTokenSecretRef` takes the place of the module's `auth_token`. Secrets never go in the
spec, so this field points at a Secret key in the XR's namespace. It needs transit encryption.

| Field | Type | Default | Maps to | Module variable |
|-------|------|---------|---------|-----------------|
| `applyImmediately` | boolean |  | ReplicationGroup.spec.forProvider.applyImmediately | `apply_immediately` |
| `atRestEncryptionEnabled` | boolean | `true` | ReplicationGroup.spec.forProvider.atRestEncryptionEnabled | `at_rest_encryption_enabled` |
| `authTokenSecretRef` | object |  | ReplicationGroup.spec.forProvider.authTokenSecretRef | `auth_token` |
| `authTokenUpdateStrategy` | string |  | ReplicationGroup.spec.forProvider.authTokenUpdateStrategy | `auth_token_update_strategy` |
| `autoMinorVersionUpgrade` | boolean |  | ReplicationGroup.spec.forProvider.autoMinorVersionUpgrade | `auto_minor_version_upgrade` |
| `automaticFailoverEnabled` | boolean |  | ReplicationGroup.spec.forProvider.automaticFailoverEnabled | `automatic_failover_enabled` |
| `availabilityZone` | string |  | Cluster.spec.forProvider.availabilityZone | `availability_zone` |
| `azMode` | string |  | Cluster.spec.forProvider.azMode | `az_mode` |
| `clusterMode` | string |  | ReplicationGroup.spec.forProvider.clusterMode | `cluster_mode` |
| `clusterModeEnabled` | boolean | `false` | ReplicationGroup.spec.forProvider.numNodeGroups, ReplicationGroup.spec.forProvider.automaticFailoverEnabled, parameter cluster-enabled=yes | `cluster_mode_enabled` |
| `createCluster` | boolean | `false` | Cluster | `create_cluster` |
| `createParameterGroup` | boolean | `false` | ParameterGroup | `create_parameter_group` |
| `createPrimaryGlobalReplicationGroup` | boolean | `false` | GlobalReplicationGroup | `create_primary_global_replication_group` |
| `createReplicationGroup` | boolean | `true` | ReplicationGroup | `create_replication_group` |
| `createSecondaryGlobalReplicationGroup` | boolean | `false` | ReplicationGroup joins globalReplicationGroupId (module "global" replication group) | `create_secondary_global_replication_group` |
| `createSecurityGroup` | boolean | `true` | SecurityGroup | `create_security_group` |
| `createSubnetGroup` | boolean | `true` | SubnetGroup | `create_subnet_group` |
| `dataTieringEnabled` | boolean |  | ReplicationGroup.spec.forProvider.dataTieringEnabled | `data_tiering_enabled` |
| `description` | string |  | ReplicationGroup.spec.forProvider.description / GlobalReplicationGroup.spec.forProvider.globalReplicationGroupDescription | `description` |
| `engine` | string | `redis` | ReplicationGroup.spec.forProvider.engine | `engine` |
| `engineVersion` | string |  | ReplicationGroup.spec.forProvider.engineVersion | `engine_version` |
| `finalSnapshotIdentifier` | string |  | ReplicationGroup.spec.forProvider.finalSnapshotIdentifier / Cluster.spec.forProvider.finalSnapshotIdentifier (deletionPolicy Delete only) | `final_snapshot_identifier` |
| `globalReplicationGroupId` | string |  | ReplicationGroup.spec.forProvider.globalReplicationGroupId | `global_replication_group_id` |
| `globalReplicationGroupIdSuffix` | string |  | GlobalReplicationGroup.spec.forProvider.globalReplicationGroupIdSuffix | `global_replication_group_id_suffix` |
| `ipDiscovery` | string |  | ReplicationGroup.spec.forProvider.ipDiscovery | `ip_discovery` |
| `kmsKeyArn` | string |  | ReplicationGroup.spec.forProvider.kmsKeyId | `kms_key_arn` |
| `logDeliveryConfiguration` | map[object] | `{"slow-log": {"destinationType": "cloudwatch-logs", "logFormat": "json"}}` | ReplicationGroup.spec.forProvider.logDeliveryConfiguration + cloudwatchlogs Group (one per key) | `log_delivery_configuration` |
| `maintenanceWindow` | string |  | ReplicationGroup.spec.forProvider.maintenanceWindow | `maintenance_window` |
| `multiAzEnabled` | boolean | `false` | ReplicationGroup.spec.forProvider.multiAzEnabled | `multi_az_enabled` |
| `networkType` | string |  | ReplicationGroup.spec.forProvider.networkType | `network_type` |
| `nodeType` | string |  | ReplicationGroup.spec.forProvider.nodeType | `node_type` |
| `notificationTopicArn` | string |  | ReplicationGroup.spec.forProvider.notificationTopicArn | `notification_topic_arn` |
| `numCacheClusters` | number |  | ReplicationGroup.spec.forProvider.numCacheClusters | `num_cache_clusters` |
| `numCacheNodes` | number | `1` | Cluster.spec.forProvider.numCacheNodes | `num_cache_nodes` |
| `numNodeGroups` | number |  | ReplicationGroup.spec.forProvider.numNodeGroups | `num_node_groups` |
| `outpostMode` | string |  | Cluster.spec.forProvider.outpostMode | `outpost_mode` |
| `parameterGroupDescription` | string |  | ParameterGroup.spec.forProvider.description | `parameter_group_description` |
| `parameterGroupFamily` | string |  | ParameterGroup.spec.forProvider.family | `parameter_group_family` |
| `parameterGroupName` | string |  | ParameterGroup name / ReplicationGroup.spec.forProvider.parameterGroupName | `parameter_group_name` |
| `parameters` | []object |  | ParameterGroup.spec.forProvider.parameter | `parameters` |
| `port` | number |  | ReplicationGroup.spec.forProvider.port | `port` |
| `preferredAvailabilityZones` | []string |  | Cluster.spec.forProvider.preferredAvailabilityZones | `preferred_availability_zones` |
| `preferredCacheClusterAzs` | []string |  | ReplicationGroup.spec.forProvider.preferredCacheClusterAzs | `preferred_cache_cluster_azs` |
| `preferredOutpostArn` | string |  | Cluster.spec.forProvider.preferredOutpostArn | `preferred_outpost_arn` |
| `region` | string | | provider region of every MR; overrides root `region` | `region` |
| `replicasPerNodeGroup` | number |  | ReplicationGroup.spec.forProvider.replicasPerNodeGroup | `replicas_per_node_group` |
| `securityGroupDescription` | string |  | SecurityGroup.spec.forProvider.description | `security_group_description` |
| `securityGroupIds` | []string |  | ReplicationGroup.spec.forProvider.securityGroupIds | `security_group_ids` |
| `securityGroupName` | string |  | SecurityGroup.spec.forProvider.name | `security_group_name` |
| `securityGroupNames` | []string |  | ReplicationGroup.spec.forProvider.securityGroupNames | `security_group_names` |
| `securityGroupRules` | map[object] |  | SecurityGroupIngressRule / SecurityGroupEgressRule (one per key) | `security_group_rules` |
| `securityGroupTags` | map[string] |  | SecurityGroup.spec.forProvider.tags | `security_group_tags` |
| `snapshotArns` | []string |  | ReplicationGroup.spec.forProvider.snapshotArns | `snapshot_arns` |
| `snapshotName` | string |  | ReplicationGroup.spec.forProvider.snapshotName | `snapshot_name` |
| `snapshotRetentionLimit` | number |  | ReplicationGroup.spec.forProvider.snapshotRetentionLimit | `snapshot_retention_limit` |
| `snapshotWindow` | string |  | ReplicationGroup.spec.forProvider.snapshotWindow | `snapshot_window` |
| `subnetGroupDescription` | string |  | SubnetGroup.spec.forProvider.description | `subnet_group_description` |
| `subnetGroupName` | string |  | SubnetGroup external name / ReplicationGroup.spec.forProvider.subnetGroupName | `subnet_group_name` |
| `subnetIds` | []string |  | SubnetGroup.spec.forProvider.subnetIds | `subnet_ids` |
| `transitEncryptionEnabled` | boolean | `true` | ReplicationGroup.spec.forProvider.transitEncryptionEnabled | `transit_encryption_enabled` |
| `transitEncryptionMode` | string |  | ReplicationGroup.spec.forProvider.transitEncryptionMode | `transit_encryption_mode` |
| `userGroupIds` | []string |  | ReplicationGroup.spec.forProvider.userGroupIds | `user_group_ids` |
| `vpcId` | string |  | SecurityGroup.spec.forProvider.vpcId | `vpc_id` |

| Module variable | Why not |
|-----------------|---------|
| `cluster_id` | spec.name names the cluster (a cluster added to the replication group is <name>-member) |
| `create` | the XR existing is what creates the cache |
| `replication_group_id` | spec.name is the replication group id; adding a cluster to a replication group this XR does not own is not supported |
| `security_group_use_name_prefix` | Crossplane needs a deterministic name: the group is named securityGroupName, default spec.name |
| `tags` | shared field: spec.tags |
| `timeouts` | Terraform operation timeouts; Crossplane keeps reconciling instead |


## `spec.gcp`

`terraform-google-modules/memorystore/google@16.4.1` has one module per product, so this block
has one sub-block per product with that module's inputs, camelCased. Set at most one, and only
the one `engine`/`clusterMode` pick (the schema rejects the others). Defaults are the module's.
Resources go in the registry setting `gcpProject` (chart value `gcp.project`), else the
ProviderConfig's project.

These rules follow the modules:

- Redis `replicaCount` and `readReplicasMode` are sent only with `tier: STANDARD_HA`.
- Redis Cluster sends `persistenceConfig.rdbConfig` only with `mode: RDB`, `aofConfig` only with `AOF`.
- `zoneDistributionConfigZone` is sent only with `SINGLE_ZONE`.
- Valkey's network is `projects/<networkProject, else gcpProject>/global/networks/<network>`.
- Memcached `displayName` defaults to `spec.name`.
- `serviceConnectionPolicies` (Redis Cluster, Valkey) creates one PSC policy per key in the
  network: name = key, subnets from `subnetNames` in the cache's region.
- Redis `authEnabled: true`: Google generates the AUTH string. It goes to the connection Secret
  `<metadata.name>-auth` in the XR's namespace, never to the status.

### `spec.gcp.redis`: Memorystore for Redis

Module root module; composes redis `Instance`.

| Field | Type | Module default | MR field | Module variable |
|-------|------|----------------|----------|-----------------|
| `alternativeLocationId` | string |  | alternativeLocationId | `alternative_location_id` |
| `authEnabled` | boolean | `false` | authEnabled | `auth_enabled` |
| `authorizedNetwork` | string |  | authorizedNetwork | `authorized_network` |
| `connectMode` | string |  | connectMode | `connect_mode` |
| `customerManagedKey` | string |  | customerManagedKey | `customer_managed_key` |
| `displayName` | string |  | displayName | `display_name` |
| `locationId` | string |  | locationId | `location_id` |
| `maintenancePolicy` | object |  | maintenancePolicy | `maintenance_policy` |
| `memorySizeGb` | number | `1` | memorySizeGb | `memory_size_gb` |
| `persistenceConfig` | object |  | persistenceConfig | `persistence_config` |
| `readReplicasMode` | string | `"READ_REPLICAS_DISABLED"` | readReplicasMode | `read_replicas_mode` |
| `redisConfigs` | map |  | redisConfigs | `redis_configs` |
| `redisVersion` | string |  | redisVersion | `redis_version` |
| `region` | string |  | region | `region` |
| `replicaCount` | number |  | replicaCount | `replica_count` |
| `reservedIpRange` | string |  | reservedIpRange | `reserved_ip_range` |
| `secondaryIpRange` | string |  | secondaryIpRange | `secondary_ip_range` |
| `tier` | string | `"STANDARD_HA"` | tier | `tier` |
| `transitEncryptionMode` | string | `"SERVER_AUTHENTICATION"` | transitEncryptionMode | `transit_encryption_mode` |

### `spec.gcp.redisCluster`: Memorystore for Redis Cluster

Module `modules/redis-cluster`; composes redis `Cluster` (+ `ServiceConnectionPolicy` per `serviceConnectionPolicies` key).

| Field | Type | Module default | MR field | Module variable |
|-------|------|----------------|----------|-----------------|
| `authorizationMode` | string | `"AUTH_MODE_DISABLED"` | authorizationMode | `authorization_mode` |
| `clusterRole` | string |  | crossClusterReplicationConfig.clusterRole | `cluster_role` |
| `kmsKey` | string |  | kmsKey | `kms_key` |
| `network` | []string |  | pscConfigs[].network | `network` |
| `nodeType` | string |  | nodeType | `node_type` |
| `persistenceConfig` | object |  | persistenceConfig | `persistence_config` |
| `primaryCluster` | string |  | crossClusterReplicationConfig.primaryCluster.cluster | `primary_cluster` |
| `redisConfigs` | object |  | redisConfigs | `redis_configs` |
| `region` | string |  | region | `region` |
| `replicaCount` | number | `0` | replicaCount | `replica_count` |
| `secondaryClusters` | []string |  | crossClusterReplicationConfig.secondaryClusters[].cluster | `secondary_clusters` |
| `serviceConnectionPolicies` | map |  | ServiceConnectionPolicy (one per entry) | `service_connection_policies` |
| `shardCount` | number | `3` | shardCount | `shard_count` |
| `transitEncryptionMode` | string | `"TRANSIT_ENCRYPTION_MODE_DISABLED"` | transitEncryptionMode | `transit_encryption_mode` |
| `weeklyMaintenanceWindow` | object |  | maintenancePolicy.weeklyMaintenanceWindow | `weekly_maintenance_window` |
| `zoneDistributionConfigMode` | string | `"MULTI_ZONE"` | zoneDistributionConfig.mode | `zone_distribution_config_mode` |
| `zoneDistributionConfigZone` | string |  | zoneDistributionConfig.zone | `zone_distribution_config_zone` |

### `spec.gcp.valkey`: Memorystore for Valkey

Module `modules/valkey`; composes memorystore `Instance` (+ `ServiceConnectionPolicy` per key).

| Field | Type | Module default | MR field | Module variable |
|-------|------|----------------|----------|-----------------|
| `authorizationMode` | string | `"AUTH_DISABLED"` | authorizationMode | `authorization_mode` |
| `automatedBackupConfig` | object |  | automatedBackupConfig | `automated_backup_config` |
| `engineConfigs` | object |  | engineConfigs | `engine_configs` |
| `engineVersion` | string | `"VALKEY_8_0"` | engineVersion | `engine_version` |
| `gcsSource` | string |  | gcsSource.uris | `gcs_source` |
| `instanceRole` | string |  | crossInstanceReplicationConfig.instanceRole | `instance_role` |
| `kmsKey` | string |  | kmsKey | `kms_key` |
| `location` | string |  | location | `location` |
| `maintenanceVersion` | string |  | maintenanceVersion | `maintenance_version` |
| `managedBackupSource` | string |  | managedBackupSource.backup | `managed_backup_source` |
| `mode` | string |  | mode | `mode` |
| `network` | string |  | desiredPscAutoConnections[].network | `network` |
| `networkProject` | string |  | desiredPscAutoConnections[].network | `network_project` |
| `nodeType` | string |  | nodeType | `node_type` |
| `persistenceConfig` | object |  | persistenceConfig | `persistence_config` |
| `primaryInstance` | string |  | crossInstanceReplicationConfig.primaryInstance.instance | `primary_instance` |
| `replicaCount` | number | `0` | replicaCount | `replica_count` |
| `secondaryInstance` | []string |  | crossInstanceReplicationConfig.secondaryInstances[].instance | `secondary_instance` |
| `serverCaMode` | string |  | serverCaMode | `server_ca_mode` |
| `serverCaPool` | string |  | serverCaPool | `server_ca_pool` |
| `serviceConnectionPolicies` | map |  | ServiceConnectionPolicy (one per entry) | `service_connection_policies` |
| `shardCount` | number | `3` | shardCount | `shard_count` |
| `transitEncryptionMode` | string | `"TRANSIT_ENCRYPTION_DISABLED"` | transitEncryptionMode | `transit_encryption_mode` |
| `weeklyMaintenanceWindow` | []object |  | maintenancePolicy.weeklyMaintenanceWindow | `weekly_maintenance_window` |
| `zoneDistributionConfigMode` | string | `"MULTI_ZONE"` | zoneDistributionConfig.mode | `zone_distribution_config_mode` |
| `zoneDistributionConfigZone` | string |  | zoneDistributionConfig.zone | `zone_distribution_config_zone` |

### `spec.gcp.memcache`: Memorystore for Memcached

Module `modules/memcache`; composes memcache `Instance`.

| Field | Type | Module default | MR field | Module variable |
|-------|------|----------------|----------|-----------------|
| `authorizedNetwork` | string |  | authorizedNetwork | `authorized_network` |
| `cpuCount` | number | `1` | nodeConfig.cpuCount | `cpu_count` |
| `displayName` | string |  | displayName | `display_name` |
| `maintenancePolicy` | object |  | maintenancePolicy | `maintenance_policy` |
| `memcacheVersion` | string |  | memcacheVersion | `memcache_version` |
| `memorySizeMb` | number | `1024` | nodeConfig.memorySizeMb | `memory_size_mb` |
| `nodeCount` | number | `1` | nodeCount | `node_count` |
| `params` | map |  | memcacheParameters.params | `params` |
| `region` | string |  | region | `region` |
| `zones` | []string |  | zones | `zones` |

Not modelled, in every GCP module:

| Module variable | Why not |
|-----------------|---------|
| `enable_apis` | the platform enables APIs, not an XR |
| `labels` | shared field: spec.tags |
| `name` | shared field: spec.name |
| `project_id` | the provider's project (setting gcpProject), like the AWS account |
| `deletion_protection_enabled` | shared field: spec.deletionPolicy (Retain turns it on) |
| `instance_id` | shared field: spec.name |

## Examples

### Minimal (AWS)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Cache
metadata:
  name: sessions
  namespace: default
spec:
  name: example-sessions
  provider: aws
  region: us-east-1
  networkRef:
    name: main            # a NetworkLookup in this namespace
  aws:
    nodeType: cache.t4g.micro
```

### Full (AWS)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Cache
metadata:
  name: orders
  namespace: default
spec:
  name: example-orders
  provider: aws
  deletionPolicy: Delete          # final snapshot example-orders-final is taken on delete
  writeConnectionSecretToRef:
    name: orders-cache            # default: cache-orders
  tags:
    team: orders
  # shared by every cloud: the same spec works with provider: gcp plus a gcp block
  region: us-east-1
  engine: valkey
  engineVersion: "8.0"
  transitEncryption: true
  highAvailability: true
  replicas: 1
  parameters:
    maxmemory-policy: allkeys-lru
  maintenanceWindow:
    day: sunday
    startTime: "05:00"
  applyUpdatesInMaintenanceWindow: true   # apply pending patches in that window
  networkRef:
    name: main
    subnets: private              # default: elasticache subnets if the VPC has them, else private
  aws:
    nodeType: cache.r7g.large
    authTokenSecretRef:           # kubectl create secret generic orders-cache-auth --from-literal=token=...
      name: orders-cache-auth
      key: token
    snapshotRetentionLimit: 7
    snapshotWindow: "03:00-05:00"
    securityGroupRules:
      app:
        description: from the app subnets
        cidrIpv4: 10.0.0.0/16
    logDeliveryConfiguration:
      slow-log:
        destinationType: cloudwatch-logs
        logFormat: json
        cloudwatchLogGroupRetentionInDays: 30
      engine-log:
        destinationType: cloudwatch-logs
        logFormat: json
```

### Minimal (GCP)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Cache
metadata:
  name: sessions-gcp
  namespace: default
spec:
  name: example-sessions
  provider: gcp
  region: us-central1
  networkRef:
    name: main            # a NetworkLookup (gcp) in this namespace
  gcp:
    redis:
      memorySizeGb: 1
```

### Full (GCP, Valkey cluster)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Cache
metadata:
  name: orders-gcp
  namespace: default
spec:
  name: example-orders
  provider: gcp
  deletionPolicy: Delete
  writeConnectionSecretToRef:
    name: orders-cache            # default: cache-orders-gcp
  tags:
    team: orders
  region: us-central1
  engine: valkey                  # -> Memorystore for Valkey
  engineVersion: "8.0"            # -> VALKEY_8_0
  transitEncryption: true         # -> SERVER_AUTHENTICATION
  highAvailability: true          # -> zoneDistributionConfig MULTI_ZONE
  replicas: 1
  clusterMode: true               # -> mode CLUSTER
  shards: 3
  parameters:
    maxmemory-policy: allkeys-lru
  maintenanceWindow:
    day: sunday
    startTime: "05:00"
  applyUpdatesInMaintenanceWindow: true   # apply pending patches in that window
  networkRef:
    name: main
  gcp:
    valkey:
      nodeType: SHARED_CORE_NANO
      authorizationMode: IAM_AUTH
      persistenceConfig:
        mode: RDB
        rdbConfig:
          rdbSnapshotPeriod: ONE_HOUR
      serviceConnectionPolicies:
        orders-valkey:            # PSC policy for the network; one per network and region is enough
          subnetNames: [memorystore]
```

### Baseline Guardrail

Policy for Caches comes from `Guardrail`s the platform team deploys, not from the XR. The
suggested baseline, [examples/guardrail-baseline.yaml](examples/guardrail-baseline.yaml),
is not installed by the chart; the platform team applies it (and edits it to taste):

```yaml
# Suggested baseline for Cache. A starting point for the platform team; not installed by the chart.
# Root-field locks bind every cloud: a lock on transitEncryption also rejects aws.transitEncryptionEnabled: false
# and gcp.<product>.transitEncryptionMode: ...DISABLED. GCP Memcached has neither TLS nor AUTH, so this baseline
# rejects it. To allow one, add an exception that ignores transitEncryption and auth, and have that cache set
# transitEncryption: false and auth: false (under an exception a lock still applies as a default).
apiVersion: platform.zcentric.com/v1alpha1
kind: Guardrail
metadata:
  name: cache-baseline
spec:
  target:
    kind: Cache
  locked:
    # TLS in transit on every cloud
    transitEncryption: true
    # clients authenticate: AWS needs aws.authTokenSecretRef or aws.userGroupIds; GCP Redis AUTH, Redis Cluster / Valkey IAM
    auth: true
    # survive losing a zone: multi-AZ + automatic failover (AWS), STANDARD_HA / MULTI_ZONE (GCP); one replica by default
    highAvailability: true
    # customer-managed keys for data at rest: uncomment with your keys (one region per Guardrail; scope it with
    # namespaceSelector). Each cache uses its own cloud's entry; GCP Memcached is rejected (no CMEK).
    # encryptionKey:
    #   aws: arn:aws:kms:us-east-1:111122223333:key/1234abcd-12ab-34cd-56ef-1234567890ab
    #   gcp: projects/my-project/locations/us-central1/keyRings/platform/cryptoKeys/cache
    # Or, for every region at once: each cache uses its namespace's KeyLookup named platform-key.
    # encryptionKeyRef: { name: platform-key }
    aws:
      # encrypted at rest, always (GCP always encrypts at rest)
      atRestEncryptionEnabled: true
      # the cache gets its own security group (rules are explicit in the XR)
      createSecurityGroup: true
  defaults:
    # patches: a weekly window, and pending updates applied in it (AWS service updates, GCP maintenance versions)
    maintenanceWindow: { day: sunday, startTime: "06:00" }
    applyUpdatesInMaintenanceWindow: true
    aws:
      # a week of daily snapshots (AWS Redis / Valkey)
      snapshotRetentionLimit: 7
    gcp:
      redis:
        # GCP Redis: RDB snapshots every 12 hours (Standard tier)
        persistenceConfig: { persistenceMode: RDB, rdbSnapshotPeriod: TWELVE_HOURS }
  forbidden:
    # "preferred" accepts plaintext connections while migrating to TLS
    aws.transitEncryptionMode: [preferred]
    # end-of-life engine versions (root field; a version set only in aws.engineVersion is not checked)
    engineVersion: ["2.8", "3.2", "4.0", "5.0"]
  deletionPolicy:
    allowed: [Retain, Delete]
    default: Retain
  exceptions: []
```

With it in place, a cache must use TLS, authenticate clients and survive losing a zone. The
smallest AWS cache that passes needs an AUTH token; everything else comes from the baseline
(TLS, at-rest encryption, multi-AZ with one replica, the Sunday 06:00 window with updates
applied in it, 7 days of snapshots):

```yaml
# kubectl create secret generic sessions-auth --from-literal=token=<16-128 printable chars>
apiVersion: platform.zcentric.com/v1alpha1
kind: Cache
metadata:
  name: sessions
  namespace: default
spec:
  name: example-sessions
  provider: aws
  region: us-east-1
  networkRef:
    name: main
  aws:
    nodeType: cache.t4g.micro
    authTokenSecretRef: { name: sessions-auth, key: token }
```

On GCP the [minimal example](#minimal-gcp) passes as is: Redis gets `STANDARD_HA`, AUTH (the
string lands in the connection Secret) and RDB snapshots; Redis Cluster and Valkey get IAM auth
and one replica per shard.

Without the token, or turning a locked field off, the XR is rejected and nothing is created:

```
$ kubectl get cache sessions -o jsonpath='{.status.message}'
InvalidSpec: spec.auth: set aws.authTokenSecretRef (an AUTH token) or aws.userGroupIds (RBAC users)

# with highAvailability: false
GuardrailViolation: spec.highAvailability is locked to True by Guardrail cache-baseline (got False)
```

**Customer-managed keys.** Uncomment `encryptionKey` in the Guardrail and every cache it
covers encrypts at rest with your key: AWS caches with the `aws` key, GCP caches with the `gcp`
key. A cache naming another key is rejected. Keys are regional: a cache in another region is
rejected (`InvalidSpec: spec.encryptionKey.aws: the key is in us-east-1, this resource in
us-west-2 …`), so keep one Guardrail per region, scoped with `namespaceSelector`, or lock
`encryptionKeyRef.name` instead: each namespace's [KeyLookup](../keylookup/README.md) finds the key in its own region. AWS needs the
key ARN, not an alias, and the key policy must let the provider role create grants (IAM.md).
GCP Memcached has no CMEK and is rejected while the key is locked.

GCP Memcached has neither TLS nor AUTH, so the baseline rejects it. To allow one, the
platform team adds an exception that ignores `transitEncryption` and `auth`, and that cache
sets both to `false` (under an exception a lock still applies as a default):

```yaml
  exceptions:
  - name: legacy-memcached
    match: { name: '^example-legacy$', namespaces: [team-a] }
    ignore: [transitEncryption, auth]
    reason: "Memcached for the legacy session store, SEC-456"
```

### In a Helm chart

```yaml
# templates/cache.yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Cache
metadata:
  name: {{ .Release.Name }}
spec:
  name: {{ .Release.Name }}-{{ .Release.Namespace }}
  provider: {{ .Values.cache.provider }}
  region: {{ .Values.cache.region }}
  engineVersion: {{ .Values.cache.engineVersion | quote }}
  replicas: {{ .Values.cache.replicas }}
  networkRef: { name: main }
  {{ .Values.cache.provider }}: {{- toYaml (index .Values.cache .Values.cache.provider) | nindent 4 }}
```

```yaml
# values.yaml
cache:
  provider: aws
  region: us-east-1
  engineVersion: "7.1"
  replicas: 1
  aws:
    nodeType: cache.t4g.small
    securityGroupRules:
      app: { cidrIpv4: 10.0.0.0/16 }
  gcp:
    redis: { memorySizeGb: 2 }
```

The `NetworkLookup` is usually created once per namespace by the platform team, or by the
app chart if the app owns it.

## Connection Secret

Once the cache has an endpoint, the composition writes a Secret for the app, in the XR's
namespace: `cache-<metadata.name>`, or `spec.writeConnectionSecretToRef.name`. The keys are
the same on every cloud, so an app chart works unchanged on AWS and GCP:

| Key | Value |
|-----|-------|
| `CACHE_HOST`, `CACHE_PORT` | `status.endpoint`: primary / configuration / discovery endpoint |
| `CACHE_READER_HOST`, `CACHE_READER_PORT` | `status.readerEndpoint`, when there is one |
| `CACHE_ENGINE` | `redis`, `valkey` or `memcached` |
| `CACHE_REGION` | region |
| `CACHE_TLS` | `true` / `false`: whether clients must use TLS |
| `CACHE_AUTH_TOKEN` | the AUTH token: copied from `aws.authTokenSecretRef` on AWS; the string Google generates with `gcp.redis.authEnabled`. Absent without AUTH (and with GCP IAM auth) |
| `CACHE_CA_CERT` | GCP Redis: the server CA certificate, needed to verify TLS. AWS uses public CAs |
| `CACHE_URL` | `rediss://:<token>@host:port` (`redis://` without TLS, no `:<token>@` without AUTH; the token is URL-encoded); `memcached://host:port` |

Until the endpoint exists there is no Secret, so a pod that uses it waits instead of starting
half-configured. A key the provider stops reporting for a moment keeps its last value. The
token is copied, so rotate it by changing the source Secret: the connection Secret follows on
the next reconcile, within about a minute. It never appears in the XR's status.

To pick the name yourself:

```yaml
spec:
  writeConnectionSecretToRef:
    name: sessions-redis      # default: cache-<metadata.name>
```

The app reads it with `envFrom`:

```yaml
envFrom:
- secretRef: { name: cache-sessions }
```

## Deletion

| `deletionPolicy` | While it exists | When the XR is deleted |
|------------------|-----------------|------------------------|
| `Delete` | — | deleted. AWS Redis/Valkey take a final snapshot: `aws.finalSnapshotIdentifier`, default `<name>-final`. |
| `Retain` | MRs are `Observe, Create, Update, LateInitialize`; GCP deletion protection on | **the cache and its supporting resources stay in the cloud** |
| `Force` | — | deleted with **no final snapshot**: data loss |

ElastiCache has no deletion-protection flag, so on AWS `Retain` protects only through the
management policies. GCP products get `deletionProtection` (Redis, Memcached) or
`deletionProtectionEnabled` (Redis Cluster, Valkey) set while `Retain`. Memcached has no
snapshots, and GCP takes none on delete, so there `Delete` and `Force` behave the same.

To delete a `Retain` cache:

1. Set `deletionPolicy: Delete`.
2. Wait until the XR shows `SYNCED=True` (on GCP this also turns deletion protection off).
3. Delete the XR.

With Helm, `helm upgrade` with the new value, then `helm uninstall`. An AWS final snapshot
outlives the cache; remove it in AWS when you no longer need it. If a snapshot with that name
already exists, the delete fails. Set `aws.finalSnapshotIdentifier` to a new name.

## Status

| Field | Description |
|-------|-------------|
| `status.message` | `Composed`; `Waiting for NetworkLookup <name>: <reason>`; or the rejection reason and message |
| `status.endpoint.address` / `port` | where clients connect, on every cloud: AWS primary (or cluster-mode configuration, or Memcached cluster) endpoint; GCP Redis `host`; Redis Cluster / Valkey first discovery endpoint; Memcached discovery endpoint |
| `status.readerEndpoint.address` / `port` | AWS reader endpoint; GCP Redis read endpoint (with replicas) |
| `status.aws.replicationGroupId` / `Arn` | the replication group |
| `status.aws.replicationGroupPrimaryEndpointAddress` | write endpoint (cluster mode disabled) |
| `status.aws.replicationGroupReaderEndpointAddress` | read endpoint (cluster mode disabled) |
| `status.aws.replicationGroupConfigurationEndpointAddress` | endpoint in cluster mode |
| `status.aws.replicationGroupPort`, `replicationGroupMemberClusters`, `replicationGroupEngineVersionActual` | as in the module outputs |
| `status.aws.clusterArn`, `clusterAddress`, `clusterConfigurationEndpoint`, `clusterCacheNodes`, `clusterEngineVersionActual` | standalone or member cluster |
| `status.aws.globalReplicationGroupId` / `Arn` | global primary |
| `status.aws.parameterGroupId` / `Arn`, `subnetGroupName`, `securityGroupId` / `Arn` | supporting resources |
| `status.aws.cloudwatchLogGroups.<key>` | log group ARN per `logDeliveryConfiguration` key |
| `status.gcp.id` | the instance / cluster |
| `status.gcp.host`, `port`, `readEndpoint`, `region`, `currentLocationId`, `persistenceIamIdentity`, `serverCaCerts` | GCP Redis (module outputs) |
| `status.gcp.discoveryEndpoints`, `pscConnections` | GCP Redis Cluster |
| `status.gcp.discoveryEndpoints`, `endpoints`, `pscAutoConnection` | GCP Valkey |
| `status.gcp.discovery`, `nodes`, `region` | GCP Memcached |
| `status.maintenance.lastChecked`, `applied`, `message` | `applyUpdatesInMaintenanceWindow`: last check in the window, what was applied (AWS service update names / GCP maintenance version), result or error |
| `status.guardrails.applied` / `exceptions` | Guardrails and exceptions that applied (audit) |

A field appears once the provider has observed the value. On a live cache whose
`NetworkLookup` is gone, the last values stay.
