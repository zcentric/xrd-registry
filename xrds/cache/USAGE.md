# Cache — Usage

## Shared fields

| Field | Required | Default | Description |
|-------|----------|---------|-------------|
| `spec.name` | yes | | Names the replication group (or cluster), subnet group and security group. Lowercase, digits and `-`, at most 40 characters (the ElastiCache id limit). Immutable. |
| `spec.provider` | yes | | `aws`. Immutable. |
| `spec.tags` | no | `{}` | Tags on every resource. The platform sets `managed-by`, `xr-namespace` and `xr-name`; setting them yourself is rejected. |
| `spec.deletionPolicy` | no | Guardrail default, else `Retain` | See [Deletion](#deletion). |

## Network

Choose one of these:

- **`networkRef: { name, subnets }`**: names a `NetworkLookup` in the same namespace. `subnets`
  picks the tier (`elasticache`, `private`, `database`, `intra`, `public`, `redshift`,
  `outpost`). If unset, the cache uses `elasticache` when the VPC has those subnets, else
  `private`. Explicit `vpcId` or `subnetIds` override what the lookup found.
- **`vpcId` + `subnetIds`**: set by hand.
- **`createSubnetGroup: false` + `subnetGroupName`** (and `createSecurityGroup: false` +
  `securityGroupIds`): use groups that already exist.

## `spec.aws`

This block has every input of `terraform-aws-modules/elasticache/aws@1.11.2`, camelCased, with
the module's types and nesting, plus `networkRef`. Defaults are the module's and apply when a
field is unset. A Guardrail `defaults` or `locked` value takes precedence over them. You may
leave a locked field unset or set it to the locked value; any other value is rejected.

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
| `networkRef` | object |  | registry field | — |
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
| `region` | string | | provider region of every MR (required) | `region` |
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

## Examples

### Minimal

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Cache
metadata:
  name: sessions
  namespace: default
spec:
  name: example-sessions
  provider: aws
  aws:
    region: us-east-1
    nodeType: cache.t4g.micro
    networkRef:
      name: main          # a NetworkLookup in this namespace
```

### Full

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
  tags:
    team: orders
  aws:
    region: us-east-1
    networkRef:
      name: main
      subnets: private            # default: elasticache subnets if the VPC has them, else private
    engine: valkey
    engineVersion: "8.0"
    nodeType: cache.r7g.large
    numCacheClusters: 2
    multiAzEnabled: true
    authTokenSecretRef:           # kubectl create secret generic orders-cache-auth --from-literal=token=...
      name: orders-cache-auth
      key: token
    createParameterGroup: true
    parameterGroupFamily: valkey8
    parameters:
    - { name: maxmemory-policy, value: allkeys-lru }
    snapshotRetentionLimit: 7
    snapshotWindow: "03:00-05:00"
    maintenanceWindow: "sun:05:00-sun:07:00"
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

### In a Helm chart

```yaml
# templates/cache.yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Cache
metadata:
  name: {{ .Release.Name }}
spec:
  name: {{ .Release.Name }}-{{ .Release.Namespace }}
  provider: aws
  aws: {{- toYaml .Values.cache.aws | nindent 4 }}
```

```yaml
# values.yaml
cache:
  aws:
    region: us-east-1
    nodeType: cache.t4g.small
    networkRef: { name: main }
    securityGroupRules:
      app: { cidrIpv4: 10.0.0.0/16 }
```

The `NetworkLookup` is usually created once per namespace by the platform team, or by the
app chart if the app owns it.

## Deletion

| `deletionPolicy` | While it exists | When the XR is deleted |
|------------------|-----------------|------------------------|
| `Delete` | — | deleted in AWS. Redis/Valkey take a final snapshot: `finalSnapshotIdentifier`, default `<name>-final`. |
| `Retain` | MRs are `Observe, Create, Update, LateInitialize` | **the cache and its supporting resources stay in AWS** |
| `Force` | — | deleted with **no final snapshot**: data loss |

ElastiCache has no deletion-protection flag, so `Retain` protects only through the
management policies. Memcached has no snapshots, so for it `Delete` and `Force` behave the
same.

To delete a `Retain` cache:

1. Set `deletionPolicy: Delete`.
2. Wait until the XR shows `SYNCED=True`.
3. Delete the XR.

With Helm, `helm upgrade` with the new value, then `helm uninstall`. A `Delete` final
snapshot outlives the cache; remove it in AWS when you no longer need it. If a snapshot
with that name already exists, the delete fails. Set `finalSnapshotIdentifier` to a new
name.

## Status

| Field | Description |
|-------|-------------|
| `status.message` | `Composed`; `Waiting for NetworkLookup <name>: <reason>`; or the rejection reason and message |
| `status.aws.replicationGroupId` / `Arn` | the replication group |
| `status.aws.replicationGroupPrimaryEndpointAddress` | write endpoint (cluster mode disabled) |
| `status.aws.replicationGroupReaderEndpointAddress` | read endpoint (cluster mode disabled) |
| `status.aws.replicationGroupConfigurationEndpointAddress` | endpoint in cluster mode |
| `status.aws.replicationGroupPort`, `replicationGroupMemberClusters`, `replicationGroupEngineVersionActual` | as in the module outputs |
| `status.aws.clusterArn`, `clusterAddress`, `clusterConfigurationEndpoint`, `clusterCacheNodes`, `clusterEngineVersionActual` | standalone or member cluster |
| `status.aws.globalReplicationGroupId` / `Arn` | global primary |
| `status.aws.parameterGroupId` / `Arn`, `subnetGroupName`, `securityGroupId` / `Arn` | supporting resources |
| `status.aws.cloudwatchLogGroups.<key>` | log group ARN per `logDeliveryConfiguration` key |
| `status.guardrails.applied` / `exceptions` | Guardrails and exceptions that applied (audit) |

A field appears once the provider has observed the value. On a live cache whose
`NetworkLookup` is gone, the last values stay.
