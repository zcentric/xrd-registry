# Cache — Troubleshooting

These commands use the local cluster. On a real cluster, name its context explicitly.

```bash
K="kubectl --context orbstack"
$K get caches.platform.zcentric.com -n <ns>
$K describe caches.platform.zcentric.com <xr> -n <ns>   # status.message, conditions, events
$K get networklookups.platform.zcentric.com -n <ns>     # the network it depends on
$K get managed -n <ns>                                  # composed MRs
$K describe replicationgroups.elasticache.aws.m.upbound.io <mr> -n <ns>   # provider error from AWS
```

## Common states

| Message / condition | Cause | Fix |
|---------------------|-------|-----|
| `Waiting for NetworkLookup <name>: not found` | no `NetworkLookup` of that name in the namespace | create it, or fix `networkRef.name` |
| `Waiting for NetworkLookup <name>: 0 VPCs match …` | the lookup finds no VPC (or several) | fix the lookup's `vpcId`/`vpcTags`; see networklookup TROUBLESHOOTING |
| `InvalidSpec: aws.networkRef: NetworkLookup <name> has no <tier> subnets` | the VPC has no subnets in that tier | set `networkRef.subnets` to a tier the lookup lists, or set `subnetIds` |
| `set networkRef or subnetIds …` / `set networkRef or vpcId …` (rejected at apply) | no network given | add `networkRef` |
| `authTokenSecretRef needs transitEncryptionEnabled` | AUTH needs TLS | drop `transitEncryptionEnabled: false` |
| `GuardrailViolation: aws.<field> …` | a locked field set differently (e.g. `atRestEncryptionEnabled: false`), a forbidden value (`transitEncryptionMode: preferred`), or a deletionPolicy that isn't allowed | change the XR, or ask the platform team for an exception in the named Guardrail |
| `GuardrailConflict` / `GuardrailInvalid` | two Guardrails disagree, or one is broken | platform team: `kubectl get guardrails`, read status |
| `ReservedTag: …` | `spec.tags` sets `managed-by`, `xr-namespace` or `xr-name` | remove those keys |
| `Unready resources: replication-group` for 10+ minutes | normal on real AWS: replication groups take 5–15 minutes; longer means the provider gets an error | `describe` the `ReplicationGroup` MR |
| replication group missing, `ResourcesComposed=False … unknowns` | normal for a few seconds while it waits for the subnet group, security group and parameter group IDs | wait. If it persists, describe those MRs. |
| delete hangs, `SnapshotAlreadyExistsFault` | `Delete` and a final snapshot with that name already exists | delete the old snapshot or set a new `finalSnapshotIdentifier` |
| can't connect | the security group has no rules by default | add `securityGroupRules` for your clients |
| `AccessDenied` / `UnauthorizedOperation` on an MR | the provider role lacks `iam/provider-policy.json`, or the resource (e.g. a pre-existing subnet group you named) has no `managed-by=crossplane` tag; existing resources you only *reference* are fine | apply the policy; for resources you want Crossplane to change, let the XR create them |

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
