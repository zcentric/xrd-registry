# Cache — Troubleshooting

These commands use the local cluster. On a real cluster, name its context explicitly.

```bash
K="kubectl --context orbstack"
$K get caches.platform.zcentric.com -n <ns>
$K describe caches.platform.zcentric.com <xr> -n <ns>   # status.message, conditions, events
$K get networklookups.platform.zcentric.com -n <ns>     # the network it depends on
$K get managed -n <ns>                                  # composed MRs
$K describe replicationgroups.elasticache.aws.m.upbound.io <mr> -n <ns>   # provider error from AWS
$K describe instances.redis.gcp.m.upbound.io <mr> -n <ns>  # GCP: also clusters.redis…, instances.memorystore…, instances.memcache…
```

## Common states

| Message / condition | Cause | Fix |
|---------------------|-------|-----|
| `Waiting for NetworkLookup <name>: not found` | no `NetworkLookup` of that name in the namespace | create it, or fix `networkRef.name` |
| `Waiting for NetworkLookup <name>: 0 VPCs match …` | the lookup finds no VPC (or several) | fix the lookup's `vpcId`/`vpcTags`; see networklookup TROUBLESHOOTING |
| `InvalidSpec: spec.networkRef: NetworkLookup <name> has no <tier> subnets` | the VPC has no subnets in that tier | set `networkRef.subnets` to a tier the lookup lists, or set `aws.subnetIds` |
| `InvalidSpec: spec.networkRef: NetworkLookup <name> has no GCP network` | `provider: gcp` cache pointing at an AWS lookup | point it at a `provider: gcp` NetworkLookup |
| `set networkRef or aws.subnetIds …` / `set networkRef or aws.vpcId …` (rejected at apply) | no network given | add `networkRef` |
| `gcp.<product> is for engine …` (rejected at apply) | the `gcp` sub-block doesn't match `engine`/`clusterMode` | use the sub-block for the product: redis → `redis`, redis + clusterMode → `redisCluster`, valkey → `valkey`, memcached → `memcache` |
| `InvalidSpec: spec.engineVersion: GCP Memorystore for Redis Cluster has no version field` | `engineVersion` with `clusterMode` on GCP | leave `engineVersion` unset for GCP Redis Cluster |
| `InvalidSpec: spec.engineVersion '<v>': expected "MAJOR.MINOR"` | the root version isn't `"7.2"`-shaped | use `"MAJOR.MINOR"`, or set the cloud's own version field |
| `InvalidSpec: spec.transitEncryption: true is not supported … on GCP Memorystore for Memcached` | Memcached on GCP has no TLS; often the baseline Guardrail's lock | use another engine, or ask the platform team for an exception |
| `InvalidSpec: spec.auth: set aws.authTokenSecretRef (an AUTH token) or aws.userGroupIds (RBAC users)` | `auth: true` (often the baseline Guardrail's lock) on AWS without a token or user groups | create a Secret with the token and set `aws.authTokenSecretRef`, or set `aws.userGroupIds` |
| `InvalidSpec: spec.auth: false, but aws.authTokenSecretRef / aws.userGroupIds turn AUTH on` | the two contradict | drop `auth: false`, or the token / user groups |
| `spec.aws.numCacheClusters is 1, but spec.highAvailability is locked by Guardrail …` | HA needs a replica | remove `aws.numCacheClusters` (HA adds one replica) or raise it |
| `InvalidSpec: spec.replicas: memcached has no replicas …` | replicas with memcached | size with `aws.numCacheNodes` / `gcp.memcache.nodeCount` |
| `InvalidSpec: spec.highAvailability / aws.multiAzEnabled needs at least one replica` | Multi-AZ on AWS with one node | set `replicas: 1` or more |
| `InvalidSpec: spec.parameters needs spec.engineVersion …` | AWS needs a version to pick the parameter group family | set `engineVersion` or `aws.parameterGroupFamily` |
| `InvalidSpec: … the registry setting gcpProject … is required for Valkey` | no project for the PSC connection | set chart value `gcp.project` |
| `GuardrailViolation: spec.<cloud field> is …, but spec.<root field> is locked …` | a cloud field contradicts a locked root field (e.g. `aws.transitEncryptionEnabled: false` under `transitEncryption: true`) | drop the cloud field, or set it to what the lock maps to |
| `authTokenSecretRef needs transitEncryptionEnabled` | AUTH needs TLS | drop `transitEncryptionEnabled: false` |
| `GuardrailViolation: spec.aws.<field> …` | a locked field set differently (e.g. `atRestEncryptionEnabled: false`), a forbidden value (`transitEncryptionMode: preferred`), or a deletionPolicy that isn't allowed | change the XR, or ask the platform team for an exception in the named Guardrail |
| `GuardrailConflict` / `GuardrailInvalid` | two Guardrails disagree, or one is broken | platform team: `kubectl get guardrails`, read status |
| `ReservedTag: …` | `spec.tags` sets `managed-by`, `xr-namespace` or `xr-name` | remove those keys |
| `Unready resources: replication-group` for 10+ minutes | normal on real AWS: replication groups take 5–15 minutes; longer means the provider gets an error | `describe` the `ReplicationGroup` MR |
| replication group missing, `ResourcesComposed=False … unknowns` | normal for a few seconds while it waits for the subnet group, security group and parameter group IDs | wait. If it persists, describe those MRs. |
| delete hangs, `SnapshotAlreadyExistsFault` | `Delete` and a final snapshot with that name already exists | delete the old snapshot or set a new `finalSnapshotIdentifier` |
| no `cache-<metadata.name>` Secret | the cache has no endpoint yet (it is written once one exists) | wait for `READY=True`; check `status.endpoint` |
| `CACHE_AUTH_TOKEN` missing | the `authTokenSecretRef` Secret or key doesn't exist in the namespace | create it; the connection Secret updates on the next reconcile |
| can't connect | the security group has no rules by default | add `securityGroupRules` for your clients |
| `AccessDenied` / `UnauthorizedOperation` on an MR | the provider role lacks `iam/provider-policy.json`, or the resource (e.g. a pre-existing subnet group you named) has no `managed-by=crossplane` tag; existing resources you only *reference* are fine | apply the policy; for resources you want Crossplane to change, let the XR create them |

## Updates not applied in the maintenance window

`status.maintenance.message` says what the last check in the window found:

| Message | Cause | Fix |
|---------|-------|-----|
| `no pending updates` / `no newer maintenance version` | nothing to apply | nothing |
| `applying updates failed: … AccessDenied …` | the function role lacks [iam/function-policy.json](iam/function-policy.json), or the cache isn't tagged `managed-by=crossplane` | attach the policy to the function's role |
| `some updates were not applied: <update>: <reason>` | AWS refused one (e.g. the cache is modifying) | it is retried on the next reconcile in the window |
| `reading maintenance versions failed: …` | GCP Redis: the function can't read the instance | grant `redis.instances.get` to the function |
| no `status.maintenance` at all | outside the window so far, `applyUpdatesInMaintenanceWindow` unset, or the cache isn't created yet | wait for the window |

## Deletion didn't delete

`deletionPolicy: Retain`, the default, leaves the cache in AWS. See USAGE.md "Deletion".

## aws-emulator gaps

- e2e covers:
  - the NetworkLookup → Cache flow, and waiting for the dependency;
  - the replication group with at-rest and in-transit encryption;
  - the subnet group on the looked-up subnets;
  - the security group in the VPC;
  - Guardrail rejection;
  - `Retain` and `Force` deletion.
- Covered by render tests only: cluster mode, Memcached, member clusters, global groups,
  parameter groups and log delivery.
- The emulator creates replication groups instantly and does not take real final
  snapshots. `Delete` snapshot behaviour is checked in render tests: the MR carries
  `finalSnapshotIdentifier`.
- The emulator does not enforce AUTH, TLS or security group rules. e2e checks the
  configuration, not that it is enforced.
- State lives in memory. Restarting the `aws-emulator` pod loses every resource while the MRs
  still say they exist.
- Service update actions (`applyUpdatesInMaintenanceWindow`) are not exercised in e2e; render tests stub ElastiCache.
