# Database — IAM

## AWS

Crossplane acts in the AWS account it runs in via `ClusterProviderConfig/default`
(IRSA / EKS Pod Identity on the provider pods).

## Provider policy: [iam/provider-policy.json](iam/provider-policy.json)

Changes and deletes only RDS, EC2, CloudWatch Logs and Application Auto Scaling resources tagged
`managed-by=crossplane` (AGENTS.md "Provider IAM"). RDS evaluates `aws:RequestTag` on its `Create*` /
`Restore*` actions and `aws:ResourceTag` on the rest; EC2 tag-on-create is scoped with `ec2:CreateAction`.

| Statement | Allows | Scoped by |
|-----------|--------|-----------|
| `Read` | `rds:Describe*`, `ListTagsForResource`; EC2 security group / VPC reads; log group reads; `application-autoscaling:Describe*`; `secretsmanager:DescribeSecret` | — (reads only) |
| `RdsCreateTagged` | creating / restoring instances and clusters, read replicas, subnet / parameter / cluster parameter / option groups, cluster endpoints; `AddTagsToResource` | request carries `managed-by=crossplane` |
| `RdsUseReferencedResources` | the same create / modify actions on the groups, snapshots, global clusters and parent cluster they *name* | — (using, not changing them: default parameter groups, a NetworkLookup's subnet group) |
| `RdsManageOnlyTagged` | modify, reboot, delete; parameter / option group changes; cluster endpoints; role associations; activity streams; adding a cluster instance to a cluster; tagging | resource's `managed-by=crossplane` tag |
| `RdsFinalSnapshot` | `rds:DeleteDBCluster` on `cluster-snapshot` | — (the final snapshot doesn't exist before the delete) |
| `PassDatabaseRoles` | `iam:PassRole` | `iam:PassedToService` `rds.amazonaws.com` / `monitoring.rds.amazonaws.com` |
| `RdsManagedSecret` | `secretsmanager:CreateSecret`, `TagResource`, `RotateSecret`, `CancelRotateSecret` | secret name prefix `rds!` (with `manageMasterUserPassword`) |
| `SecurityGroup*` | Aurora's security group and rules (same statements as Cache) | `managed-by` tag; `ec2:CreateAction`; VPC and prefix lists unscoped (used, not changed) |
| `LogGroupCreateOnlyTagged` / `LogGroupManageOnlyTagged` | log groups under `/aws/rds/` | `managed-by` tag |
| `ScalingTargetCreateTagged` / `ScalingManageOnlyTagged` | Aurora reader auto scaling target and policy | `managed-by` tag |
| `ServiceLinkedRole` | `iam:CreateServiceLinkedRole` | `iam:AWSServiceName` RDS / RDS auto scaling |
| `KeepManagedByTag` (Deny) | removing the `managed-by` tag | — |
| `NoOtherManagedByValue` (Deny) | creating or tagging with `managed-by` other than `crossplane` | — |
| `NoClaimingOthers` (Deny) | tagging a resource whose `managed-by` is another value | — |

### Limits

- `PassDatabaseRoles` lets the provider pass **any** role trusted by RDS (enhanced monitoring, S3 import, feature
  roles). Narrow its `Resource` to your role naming pattern if the account has others.
- `RdsManagedSecret` covers every `rds!` secret in the account: RDS tags them with its own keys, not ours.
- CloudWatch Logs has no tag-on-create key per resource type, so an untagged `/aws/rds/` log group can be claimed;
  RDS creates those groups itself when a database exports logs. An SCP closes that if it matters.
- A customer key (`encryptionKey.aws`, `kmsKeyId`, `masterUserSecretKmsKeyId`, Performance Insights or log group
  keys): its key policy must allow the provider role `kms:CreateGrant` and `kms:DescribeKey` (and RDS through
  `kms:ViaService`). Grant those in the key policy, scoped to that key.
- Activity streams also need the KMS key's permissions and create a Kinesis stream on RDS's side.

## GCP

Crossplane works in the GCP project of `ClusterProviderConfig/default` (or the registry setting `gcpProject`).
Give its service account, in that project:

| Role | For |
|------|-----|
| `roles/cloudsql.admin` | instances, replicas, databases and users |
| `roles/resourcemanager.projectIamAdmin` | only if `databaseIntegrationRoles` is used (grants to the instance's service account) |
| `roles/servicenetworking.networksAdmin` | not needed by the registry, but private IP needs private services access set up on the network once |

### Limits

- **No equivalent of the AWS `managed-by` scoping.** GCP IAM conditions can match resource names and Resource
  Manager *tags*, not *labels*. To limit what the provider can touch, give Crossplane its own project, or an IAM
  condition on an instance name prefix.
- With `encryptionKey.gcp`, the Cloud SQL service agent (`service-<number>@gcp-sa-cloud-sql.iam.gserviceaccount.com`)
  needs `roles/cloudkms.cryptoKeyEncrypterDecrypter` on the key.
- Not checked against real GCP: there is no GCP emulator. GCP is covered by render tests only.

## Apps

Apps connect with the generated password from the connection Secret. With `manageMasterUserPassword: true` they
read the secret at `DATABASE_PASSWORD_SECRET_ARN` instead, and need `secretsmanager:GetSecretValue` on it (and
`kms:Decrypt` with a customer key). IAM database authentication (`iamDatabaseAuthenticationEnabled`, GCP
`iamUsers`) needs `rds-db:connect` / `roles/cloudsql.instanceUser` + `roles/cloudsql.client` on the app's own role.

## Function permissions: [iam/function-policy.json](iam/function-policy.json)

Only for AWS engine upgrades (USAGE.md "Engine upgrades"). The provider has no Aurora blue/green, so the function
creates, switches over and deletes the blue/green deployment and deletes the old cluster itself, with the function
pod's role (`function.serviceAccountAnnotations`). In-place upgrades of RDS instances need none of it: the provider
applies them.

| Sid | Allows | Scope |
|-----|--------|-------|
| `ReadUpgradeState` | `rds:DescribeBlueGreenDeployments`, `rds:DescribeDBClusters` | unscoped read |
| `BlueGreenFromTaggedClusters` | `rds:CreateBlueGreenDeployment` on the source cluster | only clusters tagged `managed-by=crossplane` |
| `TagNewBlueGreenDeployments` | `rds:CreateBlueGreenDeployment`, `rds:AddTagsToResource` on the new deployment | only with `managed-by=crossplane` in the request (the function passes the XR's tags) |
| `RunTaggedBlueGreenDeployments` | `rds:SwitchoverBlueGreenDeployment`, `rds:DeleteBlueGreenDeployment` | only deployments tagged `managed-by=crossplane` |
| `RdsBlueGreenGreenCopy` | `rds:CreateDBCluster`, `CreateDBInstance`, `CreateDBClusterEndpoint`, `AddTagsToResource`, `ModifyDBCluster`, `PromoteReadReplicaDBCluster` | **unscoped**: RDS creates, renames and promotes the green copy under internal names with the caller's permissions, so neither names nor tags can scope it (AWS's blue/green IAM docs say the same) |
| `DeleteTaggedOldClusters` | `rds:ModifyDBCluster` (deletion protection off), `DeleteDBCluster`, `DeleteDBInstance` | only clusters / instances tagged `managed-by=crossplane` (the old cluster keeps its tags) |
| `RdsFinalSnapshotOfOldCluster` | `rds:DeleteDBCluster` on the final snapshot | unscoped: the snapshot does not exist before the delete |

`RdsBlueGreenGreenCopy` lets a compromised function pod create or modify any RDS cluster in the account. Drop it
(and the two blue/green statements) and set `upgrade.strategy: InPlace` everywhere if that is not acceptable; an
SCP denying `rds:CreateDBCluster` without the `managed-by` request tag outside blue/green is not possible either,
since RDS doesn't mark those calls.

Without these permissions the XR stays Ready and `status.aws.upgrade.message` shows the AccessDenied.
