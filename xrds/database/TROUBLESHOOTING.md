# Database — Troubleshooting

Commands assume the local cluster; on a real cluster use its context explicitly.

```bash
K="kubectl --context orbstack"
$K get databases.platform.zcentric.com -n <ns>
$K describe databases.platform.zcentric.com <xr> -n <ns>   # status.message, conditions, events
$K get managed -n <ns>                                     # composed resources
$K describe <mr-kind> <mr> -n <ns>                         # provider error
```

## Common states

| Message / condition | Cause | Fix |
|---------------------|-------|-----|
| `spec.aws is required when provider is aws`, `aws.aurora is for aurora: true`, `gcp.mysql is for engine mysql`, … | missing or wrong block for the provider, `aurora`, `engine` | use the block the root fields pick (USAGE.md) |
| `Creating the credentials Secret` | first reconcile: the password Secret comes first | normal; the database follows on the next reconcile |
| `Waiting for NetworkLookup <name>: …` | `networkRef` points at a lookup that isn't ready | fix the NetworkLookup; existing resources are kept meanwhile |
| `GuardrailViolation: …` | a field is locked to another value, a value is forbidden, or the deletionPolicy isn't allowed | change the XR, or ask the platform team for an exception in the named Guardrail |
| `InvalidSpec: spec.aws.instance.instanceClass is required` | RDS needs a size | set `aws.instance.instanceClass` |
| `InvalidSpec: spec.storageGb (or aws.instance.allocatedStorage) is required …` | RDS instances need a storage size (the module has no default) | set `spec.storageGb` |
| `InvalidSpec: spec.username (or aws.….username) is required` | RDS / Aurora need a master user name | set `spec.username` |
| `InvalidSpec: spec.aws.aurora: set networkRef or aurora.vpcId for its security group` | the module creates a security group, which needs a VPC | set `networkRef`, `aws.aurora.vpcId`, or `createSecurityGroup: false` with `vpcSecurityGroupIds` |
| `InvalidSpec: spec.storageGb: Aurora storage grows by itself` | `storageGb` with `aurora: true` | remove it |
| `InvalidSpec: spec.port: Cloud SQL ports are fixed` / `spec.engine mariadb: Cloud SQL runs postgres or mysql` | not possible on GCP | remove / use AWS |
| `InvalidSpec: spec.engineVersion …` | GCP needs a version, MySQL as `MAJOR.MINOR` | set `engineVersion` (`"16"`, `"8.0"`) or `gcp.<block>.databaseVersion` |
| `InvalidSpec: … deletionProtection … contradicts deletionPolicy …` | protection / final snapshot fields follow `deletionPolicy` | leave them unset, or change `deletionPolicy` |
| `InvalidSpec: spec.encryptionKey.aws: the key is in …` | KMS keys are regional | use a key in the database's region |
| `Instance` / `Cluster` `SYNCED=False`, `InvalidParameterCombination` | an engine version the instance class or region doesn't offer, a parameter the family doesn't have | fix the version / class / parameter; `$K describe` the MR for AWS's message |
| A cluster instance waits | it names the cluster, created first; the cluster waits for its security group | normal: a few reconciles |
| No `DATABASE_PASSWORD` in the connection Secret | `manageMasterUserPassword: true` | read the secret at `DATABASE_PASSWORD_SECRET_ARN` |

## Engine upgrades

`$K get database <name> -n <ns> -o jsonpath='{.status.aws.upgrade}'` shows where an upgrade is.

| `state` / `message` | Cause | Fix |
|---------------------|-------|-----|
| `Waiting`: `upgrade to X waits for the maintenance window …` | normal: in place happens in the window | wait, move `spec.maintenanceWindow`, or set `applyImmediately: true` |
| `Failed`: `… is a major version upgrade: set spec.aws.….allowMajorVersionUpgrade: true` | in-place major upgrade without permission | set it (or use blue/green on Aurora) |
| `Preparing`: `waiting for the cluster and the target parameter groups` | the new family's parameter groups are being created | normal: a few reconciles |
| `Failed`: `blue/green INVALID_CONFIGURATION: …` | AWS refused the deployment, usually logical replication / binlog off in the cluster parameter group | fix the parameter group, reboot the writer, then delete the deployment in AWS (`aws rds delete-blue-green-deployment --blue-green-deployment-identifier <status.aws.upgrade.blueGreenId>`) so the function creates a new one |
| `Failed`: `blue/green SWITCHOVER_FAILED: …` | AWS rolled the switchover back; the old cluster is still live | read the reason in the RDS console, fix it, delete the deployment as above |
| `message` with `AccessDenied` | the function pod's role lacks `iam/function-policy.json` | attach it (IAM.md) |
| `Upgrading` for long after the window | AWS is still upgrading, or the upgrade failed in AWS | `$K describe` the Instance / Cluster MR and check RDS events |
| `oldCluster.state: Deleting` stays | AWS still deleting the old instances, or a delete was refused | RDS events for `<name>-old<n>`; the message shows AWS's error |

A cluster MR briefly reporting `SYNCED=False` right after a switchover is normal: the MR still asked for the old
version for one reconcile.

## The credentials Secret

`database-<metadata.name>-credentials` is the only copy of the generated passwords. Deleting it while the
database lives makes the next reconcile generate a new password, and the provider then sets it on the database:
apps restart with the new value from the connection Secret. A `Retain` database outlives its XR, but the Secret
doesn't: copy it before deleting the XR.

## Deletion didn't delete

`deletionPolicy: Retain` (the default) turns deletion protection on and leaves resources in the cloud. See
USAGE.md "Deletion". With `Delete`, RDS takes a final snapshot first: deletion takes minutes.

## aws-emulator gaps

- The emulator does not evaluate IAM: e2e checks the `managed-by` tag is on the created resources.
- It runs no database engine: e2e checks the instance / cluster exist with the right settings and that the
  connection Secret holds a host and the generated password, not that a client can log in.
- An RDS instance without `databaseName` fails in the emulator (`DBName must begin with a letter`): the provider
  sends an empty name, which real RDS accepts. The examples set `databaseName`.
- Endpoints and ARNs use the emulator's host names and account `000000000000`.
- Blue/green deployments complete in seconds and nothing is replicated: e2e checks the switchover, renamed old
  cluster and its deletion, not data sync or downtime.
