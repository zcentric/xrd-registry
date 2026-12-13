# FileShare — IAM

## AWS

Crossplane acts in the AWS account it runs in via `ClusterProviderConfig/default`
(IRSA / EKS Pod Identity on the provider pods).

## Provider policy: [iam/provider-policy.json](iam/provider-policy.json)

Changes and deletes only file systems, access points and security groups tagged `managed-by=crossplane`
(AGENTS.md "Provider IAM"). EFS evaluates `aws:RequestTag` on `CreateFileSystem`, `CreateAccessPoint` and
`TagResource`, and `aws:ResourceTag` on the file system / access point for everything else. Mount targets, the
file system policy, the backup policy and the replication configuration are sub-resources: their actions are
authorised on the file system, so they are scoped by its tag.

| Statement | Allows | Scoped by |
|-----------|--------|-----------|
| `Read` | `elasticfilesystem:Describe*` (file systems, policies, mount targets, access points, replication, tags), `ListTagsForResource`; `ec2:DescribeSecurityGroups`, `DescribeSecurityGroupRules`, `DescribeVpcs`, `DescribeSubnets`, `DescribeNetworkInterfaces`, `DescribeNetworkInterfaceAttribute`, `DescribeAvailabilityZones`, `DescribeTags` | — (reads only) |
| `FileSystemCreateTagged` | `elasticfilesystem:CreateFileSystem` | request carries `managed-by=crossplane` |
| `AccessPointCreateTagged` | `elasticfilesystem:CreateAccessPoint` | request carries the tag **and** the file system has it |
| `EfsTagOnCreate` | `elasticfilesystem:TagResource` while creating a file system / access point | `elasticfilesystem:CreateAction` and the request tag |
| `EfsManageOnlyTagged` | `UpdateFileSystem`, `UpdateFileSystemProtection`, `DeleteFileSystem`, `PutLifecycleConfiguration`, `PutBackupPolicy`, `PutFileSystemPolicy`, `DeleteFileSystemPolicy`, `CreateMountTarget`, `DeleteMountTarget`, `ModifyMountTargetSecurityGroups`, `CreateReplicationConfiguration`, `DeleteReplicationConfiguration`, `DeleteAccessPoint`, `TagResource`, `UntagResource` | the file system's / access point's `managed-by=crossplane` tag |
| `MountTargetNetworkInterfaces` | `ec2:CreateNetworkInterface`, `DeleteNetworkInterface`, `ModifyNetworkInterfaceAttribute` | — (see Limits) |
| `SecurityGroupCreateTagged` | `ec2:CreateSecurityGroup` | request carries `managed-by=crossplane` |
| `SecurityGroupRuleCreateTagged` | `ec2:AuthorizeSecurityGroupIngress` / `Egress` creating tagged rules | request tag |
| `SecurityGroupInAnyVpc` | `ec2:CreateSecurityGroup` on the VPC | — (using, not changing, the VPC) |
| `SecurityGroupTagOnCreate` | `ec2:CreateTags` | `ec2:CreateAction` (only while creating the group / rules) |
| `SecurityGroupManageOnlyTagged` | rule and group changes, deletes, tags | the group's / rule's `managed-by=crossplane` tag |
| `SecurityGroupRulePrefixLists` | `ec2:ModifySecurityGroupRules` on prefix lists | — (using, not changing, prefix lists) |
| `ServiceLinkedRole` | `iam:CreateServiceLinkedRole` | `iam:AWSServiceName` = `elasticfilesystem.amazonaws.com` |
| `KeepManagedByTag` (Deny) | removing the `managed-by` tag | — |
| `NoOtherManagedByValue` (Deny) | creating or tagging with `managed-by` other than `crossplane` | — |
| `NoClaimingOthers` (Deny) | tagging a resource whose `managed-by` is another value | — |

### Limits

- `MountTargetNetworkInterfaces`: `CreateMountTarget` makes EFS create the mount target's network interface with
  the caller's EC2 permissions (likewise delete / modify). The interface carries no tags, so these EC2 actions
  can't be scoped by `managed-by`: the provider can create, delete or modify **any** network interface in the
  account. Narrow it with an SCP or permission boundary (e.g. `ec2:Subnet` / `ec2:Vpc` conditions for your VPCs), or
  give Crossplane its own account.
- Unlike S3 / ElastiCache, an **untagged** file system can't be claimed: tagging is allowed only while creating
  (`EfsTagOnCreate`) or on resources that already carry the tag.
- A customer key (`encryptionKey.aws`, `kmsKeyArn`, replication `kmsKeyId`): its key policy must allow the provider
  role `kms:CreateGrant` and `kms:DescribeKey` (EFS uses a grant). Grant those in the key policy, scoped to that key.
- Replication: the destination file system is created by EFS (its service-linked role). Replicating into an
  existing destination (`replicationConfigurationDestination.fileSystemId`) or another account may need
  `elasticfilesystem:ReplicationWrite` on the destination; not granted here, and not tested (aws-emulator does not
  evaluate IAM).
- Clients (pods, the EFS CSI driver) need no provider permissions. With `denyNonsecureTransportViaMountTarget:
  false`, or a `policyStatements` grant to IAM roles only, they need `elasticfilesystem:ClientMount` /
  `ClientWrite` (and `ClientRootAccess`) in their own role, and must mount with `iam`. The CSI driver's dynamic
  provisioning also needs `CreateAccessPoint` / `DeleteAccessPoint` in the driver's role.

## GCP

The provider's service account needs `roles/file.editor` in the project (create, update, delete Filestore
instances). With a customer key (`encryptionKey.gcp`, `kmsKeyName`), the Filestore service agent
(`service-<project number>@cloud-filer.iam.gserviceaccount.com`) needs `roles/cloudkms.cryptoKeyEncrypterDecrypter`
on the key; grant it once per key. `connectMode: PRIVATE_SERVICE_ACCESS` needs private services access on the
network, set up by the platform (`roles/servicenetworking.networksAdmin`), not by this XR. GCP IAM has no tag
scoping like `managed-by`: restrict the provider with IAM conditions on resource names if needed.

The function makes no cloud calls for FileShare (it reads the NetworkLookup / KeyLookup status).
