# FileShare XRD — design (2026-12-12)

A shared NFS file system for pods (`ReadWriteMany`): AWS EFS, GCP Filestore.

## References

- AWS: `terraform-aws-modules/efs/aws` 2.2.1 (latest). All 34 inputs in reference.yaml: 30 supported, 4 not
  (`create`, `name`, `tags`, `security_group_use_name_prefix`).
- GCP: no Filestore module on the Terraform registry. `GoogleCloudPlatform/terraform-google-cloud-filestore` 0.3.0
  exists on GitHub only and exposes a subset of the resource (no labels, deletion protection, performance, LDAP,
  replication, reserved range). So `spec.gcp` models `google_filestore_instance` directly (every argument, like
  Certificate's GCP block) and takes that module's defaults and outputs. The single `file_shares` / `networks`
  blocks are flattened (`capacityGb`, `shareName`, `network`, `connectMode` …): Filestore has exactly one of each.

## Root fields

| Root | AWS | GCP |
|------|-----|-----|
| `networkRef` (+ `subnets` tier, default `private`) | a mount target per subnet of the tier, keyed by subnet id; security group VPC | network name (full id for Shared VPC) |
| `encryptionKey` / `encryptionKeyRef` | `kmsKeyArn` + `encrypted: true` | `kmsKeyName` (zone → region for the key check) |

Not root fields: capacity (EFS is elastic; Filestore's is per tier), throughput/performance (EFS modes vs.
Filestore IOPS). They don't map.

`networkRef` is resolved in cloud code, not `common.py`: it needs the lookup, and an explicit
`aws.mountTargets` / `aws.securityGroupVpcId` / `gcp.network` wins.

## Behaviour decisions

- Module behaviour kept: no default ingress rule (nothing can mount until a rule is added; examples add the VPC
  CIDR); security group only with mount targets; NFS port 2049 default on rules.
- File system policy, mount targets, access points, backup policy and replication wait for the file system
  id / ARN (observed wrappers). An empty policy document is not written (EFS rejects it).
- `deletionPolicy`: GCP `Retain` → `deletionProtectionEnabled: true`, `Delete`/`Force` → false; a contradicting
  explicit value is `InvalidSpec`. EFS has no deletion protection: `Retain` only orphans on XR delete (documented,
  like Topic). `Force` = `Delete` on both clouds.
- Connection Secret `FILESHARE_*`: AWS `ID`, `DNS_NAME`, `MOUNT` (`<dns>:/`), `REGION`, `ACCESS_POINT_<KEY>`;
  GCP `ID`, `IP`, `SHARE_NAME`, `MOUNT` (`<ip>:/<share>`), `LOCATION`. `status.endpoint = {address, path}`.

## IAM

EFS honours `aws:RequestTag` (create, tag) and `aws:ResourceTag` (file system / access point) for every action;
sub-resources are authorised on the file system. Tag-on-create is scoped with `elasticfilesystem:CreateAction`,
so untagged file systems can't be claimed. One unscopable statement: `MountTargetNetworkInterfaces`
(`ec2:Create/Delete/ModifyNetworkInterface*` that EFS performs with the caller's permissions on untagged ENIs).
