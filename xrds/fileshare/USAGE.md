# FileShare — Usage

## Shared fields

| Field | Required | Default | Description |
|-------|----------|---------|-------------|
| `spec.name` | yes | | Names the file system (AWS: its `Name` tag and the default security group name; GCP: the Filestore instance, which must start with a letter). Lowercase, digits, `-`, 3–63 characters. Immutable. |
| `spec.provider` | yes | | `aws` or `gcp`. Immutable. Needs the matching `spec.aws` / `spec.gcp` block. |
| `spec.networkRef.name` | no | — | A [NetworkLookup](../networklookup/USAGE.md) in this namespace. AWS: one mount target in each subnet of the tier, the security group in its VPC. GCP: the instance joins its network. The XR waits, keeping what exists, while the lookup isn't ready. |
| `spec.networkRef.subnets` | no | `private` | AWS subnet tier for the mount targets: `private`, `intra`, `database`, `public`. EFS allows one mount target per AZ: use a tier with one subnet per AZ, or list `aws.mountTargets` yourself. |
| `spec.encryptionKeyRef.name` | no | — | A [KeyLookup](../keylookup/USAGE.md) in this namespace: its key fills `encryptionKey.<cloud>` (if both are set they must be the same key). |
| `spec.encryptionKey.aws` / `.gcp` | no | — | Customer-managed key for data at rest. AWS: key or alias ARN in `aws.region` → `aws.kmsKeyArn` and `aws.encrypted: true`. GCP: `projects/…/locations/<region>/keyRings/…/cryptoKeys/…` in the instance's region (a zone's region counts) → `gcp.kmsKeyName`. A cloud field you set wins. Usually locked by the platform's Guardrail. |
| `spec.tags` | no | `{}` | AWS tags / GCP labels on every taggable resource. The platform sets `managed-by`, `xr-namespace` and `xr-name`; setting them yourself is rejected. |
| `spec.deletionPolicy` | no | Guardrail default, else `Retain` | See [Deletion](#deletion). |
| `spec.writeConnectionSecretToRef.name` | no | `fileshare-<metadata.name>` | Name of the Secret apps read. See [Connection Secret](#connection-secret). |

Capacity and throughput are per cloud, not root fields: EFS grows by itself and has throughput modes, Filestore
has a fixed `capacityGb` per tier and IOPS settings. They don't mean the same thing.

## `spec.aws`

Every input of `terraform-aws-modules/efs/aws@2.2.1`, camelCased, with the module's types and nesting. Module
defaults apply when a field is unset; a Guardrail `defaults` or `locked` value takes precedence over them. These
rules follow the module:

- `encrypted` defaults to `true`; `kmsKeyArn` needs it `true` (rejected otherwise).
- `mountTargets`: one `MountTarget` per entry. Unset with `networkRef`: one per subnet of the tier, keyed by
  subnet id. Each gets the XR's security group (when created) plus its own `securityGroups`.
- `createSecurityGroup` (default `true`) creates the group only when there are mount targets, named
  `securityGroupName` (default `spec.name`), in `securityGroupVpcId` (default: the lookup's VPC). **The module
  opens no port by default**: add `securityGroupIngressRules`, e.g. `{ vpc: { cidrIpv4: <vpc cidr> } }`. Rules
  default to TCP 2049 (NFS); `referencedSecurityGroupId: self` means the group itself.
- `attachPolicy` (default `true`) writes the file system policy as `aws_iam_policy_document` does: statements of
  `sourcePolicyDocuments`, then `policyStatements` (a statement without `resources` gets the file system ARN),
  then `NonSecureTransport` (`denyNonsecureTransport`, default `true`: clients must mount with TLS) and
  `NonSecureTransportAccessedViaMountTarget` (`denyNonsecureTransportViaMountTarget`, default `true`: any
  principal may mount, write and use root **through a mount target**), then `overridePolicyDocuments`; a later
  statement replaces an earlier one with the same `Sid`. The policy follows once the file system exists. With no
  statement at all no policy is written (EFS rejects an empty one).
- `accessPoints`: one `AccessPoint` per entry (`posixUser`, `rootDirectory` with `creationInfo`), tagged
  `Name = name or key`.
- `createBackupPolicy` / `enableBackupPolicy` (both default `true`): the AWS Backup policy, `ENABLED` / `DISABLED`.
- `createReplicationConfiguration` needs `replicationConfigurationDestination` (`region` or
  `availabilityZoneName`, optional `fileSystemId`, `kmsKeyId`).
- `throughputMode: provisioned` needs `provisionedThroughputInMibps`.
- `availabilityZoneName` (One Zone storage) with `networkRef`: list `mountTargets` yourself (the subnet in that
  zone); a mount target per zone would fail.
- `lifecyclePolicy`: one policy per key set (`transitionToIa`, `transitionToArchive`, `transitionToPrimaryStorageClass`).

| Field | Type | Default | Maps to | Description |
|-------|------|---------|---------|-------------|
| `accessPoints` | map | — | `access_points` | A map of access point definitions to create |
| `attachPolicy` | boolean | `true` | `attach_policy` | Determines whether a policy is attached to the file system |
| `availabilityZoneName` | string | — | `availability_zone_name` | The AWS Availability Zone in which to create the file system. Used to create a file system that uses One Zone storage classes |
| `bypassPolicyLockoutSafetyCheck` | boolean | — | `bypass_policy_lockout_safety_check` | A flag to indicate whether to bypass the `aws_efs_file_system_policy` lockout safety check. Defaults to `false` |
| `createBackupPolicy` | boolean | `true` | `create_backup_policy` | Determines whether a backup policy is created |
| `createReplicationConfiguration` | boolean | `false` | `create_replication_configuration` | Determines whether a replication configuration is created |
| `createSecurityGroup` | boolean | `true` | `create_security_group` | Determines whether a security group is created |
| `creationToken` | string | — | `creation_token` | A unique name (a maximum of 64 characters are allowed) used as reference when creating the Elastic File System to ensure idempotent file system creation. By default generated by Terraform |
| `denyNonsecureTransport` | boolean | `true` | `deny_nonsecure_transport` | Determines whether `aws:SecureTransport` is required when connecting to elastic file system |
| `denyNonsecureTransportViaMountTarget` | boolean | `true` | `deny_nonsecure_transport_via_mount_target` | Determines whether to use the common policy option for denying nonsecure transport which allows all AWS principals when accessed via EFS mounted target |
| `enableBackupPolicy` | boolean | `true` | `enable_backup_policy` | Determines whether a backup policy is `ENABLED` or `DISABLED` |
| `encrypted` | boolean | `true` | `encrypted` | If `true`, the disk will be encrypted |
| `kmsKeyArn` | string | — | `kms_key_arn` | The ARN for the KMS encryption key. When specifying `kms_key_arn`, encrypted needs to be set to `true` |
| `lifecyclePolicy` | object | — | `lifecycle_policy` | A file system [lifecycle policy](https://docs.aws.amazon.com/efs/latest/ug/API_LifecyclePolicy.html) object |
| `mountTargets` | map | — | `mount_targets` | A map of mount target definitions to create |
| `overridePolicyDocuments` | array | — | `override_policy_documents` | List of IAM policy documents that are merged together into the exported document. In merging, statements with non-blank `sid`s will override statements with the same `sid` |
| `performanceMode` | string | — | `performance_mode` | The file system performance mode. Can be either `generalPurpose` or `maxIO`. Default is `generalPurpose` |
| `policyStatements` | map | — | `policy_statements` | A list of IAM policy [statements](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/data-sources/iam_policy_document#statement) for custom permission usage |
| `protection` | object | — | `protection` | A map of file protection configurations |
| `provisionedThroughputInMibps` | number | — | `provisioned_throughput_in_mibps` | The throughput, measured in MiB/s, that you want to provision for the file system. Only applicable with `throughput_mode` set to `provisioned` |
| `region` | string | — | `region` | Region where this resource will be managed. Defaults to the Region set in the provider configuration |
| `replicationConfigurationDestination` | object | — | `replication_configuration_destination` | A destination configuration block |
| `securityGroupDescription` | string | — | `security_group_description` | Security group description. Defaults to Managed by Terraform |
| `securityGroupEgressRules` | map | — | `security_group_egress_rules` | Map of security group egress rules to add to the security group created |
| `securityGroupIngressRules` | map | — | `security_group_ingress_rules` | Map of security group ingress rules to add to the security group created |
| `securityGroupName` | string | — | `security_group_name` | Name to assign to the security group. If omitted, Terraform will assign a random, unique name |
| `securityGroupVpcId` | string | — | `security_group_vpc_id` | The VPC ID where the security group will be created |
| `sourcePolicyDocuments` | array | — | `source_policy_documents` | List of IAM policy documents that are merged together into the exported document. Statements must have unique `sid`s |
| `throughputMode` | string | — | `throughput_mode` | Throughput mode for the file system. Defaults to `bursting`. Valid values: `bursting`, `elastic`, and `provisioned`. When using `provisioned`, also set `provisioned_throughput_in_mibps` |

Not available: `create`: the XR existing is what creates the file system; `name`: spec.name; `tags`: spec.tags;
`security_group_use_name_prefix`: Crossplane needs a deterministic name.

## `spec.gcp`

No Filestore module is published on the Terraform registry, so `spec.gcp` holds every argument of the
`google_filestore_instance` resource; the defaults (`REGIONAL`, 1 TiB share `vol1`, `NFS_V3`, `DIRECT_PEERING`,
`MODE_IPV4`) and the outputs come from `GoogleCloudPlatform/terraform-google-cloud-filestore@0.3.0` (GitHub only).
A Filestore instance has exactly one file share and one network, so their fields sit directly in `spec.gcp`.

- `location` is a zone for `BASIC_HDD`, `BASIC_SSD`, `ZONAL` and a region for `REGIONAL`, `ENTERPRISE`.
- `network`: unset with `networkRef` → the lookup's network (its name in this project, its full id for a Shared
  VPC); otherwise `default`. `PRIVATE_SERVICE_ACCESS` needs private services access set up on that network.
- `deletionProtectionEnabled` follows `spec.deletionPolicy` (`Retain` on, `Delete`/`Force` off); a value that
  contradicts it is rejected. `deletionProtectionReason` is sent only while protection is on.
- `nfsExportOptions` unset: every client in the network may mount read-write with root access (Filestore's default).

| Field | Type | Default | Maps to | Description |
|-------|------|---------|---------|-------------|
| `capacityGb` | number | `1024` | `google_filestore_instance.file_shares.capacity_gb` | File share capacity in GiB. BASIC_HDD 1-63.9 TiB, BASIC_SSD 2.5-63.9 TiB, ZONAL/REGIONAL 1-9.75 TiB in 256 GiB steps or 10-100 TiB in 2.5 TiB steps, ENTERPRISE 1-10 TiB in 256 GiB steps. |
| `connectMode` | string | `"DIRECT_PEERING"` | `google_filestore_instance.networks.connect_mode` | How the instance connects to the network: DIRECT_PEERING, PRIVATE_SERVICE_ACCESS or PRIVATE_SERVICE_CONNECT. |
| `deletionProtectionEnabled` | boolean | — | `google_filestore_instance.deletion_protection_enabled` | Whether the instance is protected against deletion. Set by spec.deletionPolicy (Retain: on); a contradicting value is rejected. |
| `deletionProtectionReason` | string | — | `google_filestore_instance.deletion_protection_reason` | Why deletion protection is on. |
| `description` | string | — | `google_filestore_instance.description` | A description of the instance. |
| `desiredReplicaState` | string | — | `google_filestore_instance.desired_replica_state` | Desired state of a replica: READY, or PAUSED to pause replication. |
| `directoryServices` | object | — | `google_filestore_instance.directory_services` | LDAP directory services for NFSv4.1 user/group lookups. |
| `initialReplication` | object | — | `google_filestore_instance.initial_replication` | Replication of this instance to a peer instance (role STANDBY, replicas[].peerInstance). |
| `kmsKeyName` | string | — | `google_filestore_instance.kms_key_name` | KMS key name used for data encryption (customer-managed key). |
| `location` | string | — | `google_filestore_instance.location` | The zone (BASIC_HDD, BASIC_SSD, ZONAL) or region (REGIONAL, ENTERPRISE) of the instance, e.g. us-central1-a or us-central1. |
| `network` | string | `"default"` | `google_filestore_instance.networks.network` | The VPC network the instance is connected to (name, or projects/{p}/global/networks/{n} for Shared VPC). |
| `networkModes` | array | `["MODE_IPV4"]` | `google_filestore_instance.networks.modes` | IP versions the instance has addresses for: MODE_IPV4, MODE_IPV6, ADDRESS_MODE_UNSPECIFIED. |
| `nfsExportOptions` | array | — | `google_filestore_instance.file_shares.nfs_export_options` | NFS export options (up to 10): which client IP ranges may mount, READ_ONLY / READ_WRITE, NO_ROOT_SQUASH / ROOT_SQUASH, the anonymous uid/gid. |
| `performanceConfig` | object | — | `google_filestore_instance.performance_config` | Custom performance (ZONAL, REGIONAL, ENTERPRISE): a fixed IOPS limit, or IOPS per TiB of capacity. |
| `protocol` | string | `"NFS_V3"` | `google_filestore_instance.protocol` | File sharing protocol: NFS_V3 or NFS_V4_1 (NFSv4.1 on ZONAL, REGIONAL and ENTERPRISE). |
| `pscConfig` | object | — | `google_filestore_instance.networks.psc_config` | Private Service Connect configuration (connectMode PRIVATE_SERVICE_CONNECT). |
| `reservedIpRange` | string | — | `google_filestore_instance.networks.reserved_ip_range` | A /29 (BASIC) or /26 (other tiers) CIDR, or the name of an allocated range (PRIVATE_SERVICE_ACCESS), for the instance IPs. |
| `shareName` | string | `"vol1"` | `google_filestore_instance.file_shares.name` | The name of the file share: [a-z][a-z0-9_]*, 1-16 characters for BASIC tiers, 1-63 for the others. Part of the mount path. |
| `sourceBackup` | string | — | `google_filestore_instance.file_shares.source_backup` | The backup the file share is restored from (projects/{p}/locations/{region}/backups/{backup}). |
| `sourceBackupdrBackup` | string | — | `google_filestore_instance.file_shares.source_backupdr_backup` | The Backup and DR backup the file share is restored from. |
| `tags` | map | — | `google_filestore_instance.tags` | Resource Manager tags bound to the instance at creation, "tagKeys/{id}" = "tagValues/{id}". Not spec.tags (those become labels). |
| `tier` | string | `"REGIONAL"` | `google_filestore_instance.tier` | The service tier: BASIC_HDD, BASIC_SSD, ZONAL, REGIONAL or ENTERPRISE (also the legacy STANDARD, PREMIUM, HIGH_SCALE_SSD). Changing it replaces the instance. |

Not available: `name`: spec.name; `project`: the provider's project (registry setting `gcpProject`); `labels`:
spec.tags; `zone`: deprecated by the provider, use `location`.

## Examples

### Minimal (AWS)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: FileShare
metadata:
  name: shared
  namespace: default
spec:
  name: example-shared
  provider: aws
  networkRef:
    name: main                      # NetworkLookup: a mount target in each private subnet, security group in its VPC
  aws:
    region: us-east-1
    securityGroupIngressRules:
      vpc:
        cidrIpv4: 10.0.0.0/16       # NFS (2049/tcp) from the VPC; the module opens nothing by default
```

### Full (AWS)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: FileShare
metadata:
  name: media
  namespace: default
spec:
  name: example-media
  provider: aws
  tags:
    team: media
  deletionPolicy: Delete
  networkRef:
    name: main
    subnets: private
  encryptionKey:
    aws: arn:aws:kms:us-east-1:111122223333:key/1234abcd-12ab-34cd-56ef-1234567890ab
  aws:
    region: us-east-1
    performanceMode: generalPurpose
    throughputMode: elastic
    lifecyclePolicy:
      transitionToIa: AFTER_30_DAYS
      transitionToPrimaryStorageClass: AFTER_1_ACCESS
    protection:
      replicationOverwrite: ENABLED
    securityGroupDescription: NFS from the app subnets
    securityGroupIngressRules:
      vpc:
        cidrIpv4: 10.0.0.0/16
        description: NFS from the VPC
    accessPoints:
      uploads:
        posixUser:
          uid: 1000
          gid: 1000
        rootDirectory:
          path: /uploads
          creationInfo:
            ownerUid: 1000
            ownerGid: 1000
            permissions: "0755"
    policyStatements:
      apps:
        actions:
        - elasticfilesystem:ClientMount
        - elasticfilesystem:ClientWrite
        principals:
        - type: AWS
          identifiers:
          - arn:aws:iam::111122223333:role/media-app
    enableBackupPolicy: true
```

### Minimal (GCP)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: FileShare
metadata:
  name: shared
  namespace: default
spec:
  name: example-shared
  provider: gcp
  networkRef:
    name: main                      # NetworkLookup (provider: gcp): the instance joins its network
  gcp:
    location: us-central1           # REGIONAL tier (default), 1 TiB share vol1
```

### Full (GCP)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: FileShare
metadata:
  name: media
  namespace: default
spec:
  name: example-media
  provider: gcp
  tags:
    team: media
  deletionPolicy: Delete
  networkRef:
    name: main
  encryptionKey:
    gcp: projects/my-project/locations/us-central1/keyRings/platform/cryptoKeys/fileshares
  gcp:
    location: us-central1-a
    tier: ZONAL
    protocol: NFS_V4_1
    capacityGb: 2560
    shareName: media
    description: Shared media for the render farm
    connectMode: PRIVATE_SERVICE_ACCESS
    nfsExportOptions:
    - ipRanges:
      - 10.0.0.0/16
      accessMode: READ_WRITE
      squashMode: ROOT_SQUASH
      anonUid: 65534
      anonGid: 65534
    performanceConfig:
      iopsPerTb:
        maxIopsPerTb: 17000
```

### Baseline Guardrail

The suggested baseline ([examples/guardrail-baseline.yaml](examples/guardrail-baseline.yaml)); the platform
team decides whether to deploy it:

```yaml
# Suggested baseline for FileShare. A starting point for the platform team; not installed by the chart.
apiVersion: platform.zcentric.com/v1alpha1
kind: Guardrail
metadata:
  name: fileshare-baseline
spec:
  target:
    kind: FileShare
  locked:
    # customer-managed keys for data at rest: uncomment with your keys (one region per Guardrail; scope it
    # with namespaceSelector), or use encryptionKeyRef: { name: platform-key } for a KeyLookup per namespace.
    # encryptionKey:
    #   aws: arn:aws:kms:us-east-1:111122223333:key/1234abcd-12ab-34cd-56ef-1234567890ab
    #   gcp: projects/my-project/locations/us-central1/keyRings/platform/cryptoKeys/fileshares
    aws:
      encrypted: true                         # encrypted at rest (the AWS-managed key unless a customer key is set)
      attachPolicy: true                      # the file system policy below is always attached
      denyNonsecureTransport: true            # TLS (mount -o tls) on every client connection
      bypassPolicyLockoutSafetyCheck: false
      createSecurityGroup: true               # mount targets get the XR's own security group
    # GCP: Filestore is always encrypted at rest and has only private IPs; nothing to lock by default.
  defaults:
    aws:
      createBackupPolicy: true                # daily AWS Backup of the file system
      enableBackupPolicy: true
  forbidden: {}
  deletionPolicy:
    allowed: [Retain, Delete]                 # Force is the same as Delete here; Retain keeps data on XR delete
    default: Retain
  exceptions: []
```

The minimal examples pass it (on AWS the file system is encrypted, TLS is required, backups are on). This one
is rejected:

```yaml
spec:
  provider: aws
  aws:
    region: us-east-1
    denyNonsecureTransport: false
```

`status.message`: `GuardrailViolation: spec.aws.denyNonsecureTransport is locked to True by Guardrail fileshare-baseline (got False)`
(the XR is `SYNCED=False`; nothing changes in AWS).

### Mounting it in pods

The XR gives you the NFS server; pods mount it through a CSI driver the platform installs once per cluster.

**AWS** ([EFS CSI driver](https://github.com/kubernetes-sigs/aws-efs-csi-driver)): static provisioning with
the file system id (and an access point) from the connection Secret. `tls` matches the baseline's
`denyNonsecureTransport`; the driver's node role needs `elasticfilesystem:ClientMount`/`ClientWrite` when the file
system policy grants IAM principals only.

```yaml
apiVersion: v1
kind: PersistentVolume
metadata: { name: media }
spec:
  capacity: { storage: 5Gi }             # required by Kubernetes, ignored by EFS
  accessModes: [ReadWriteMany]
  persistentVolumeReclaimPolicy: Retain
  storageClassName: ""
  mountOptions: [tls]
  csi:
    driver: efs.csi.aws.com
    volumeHandle: fs-0123456789abcdef0::fsap-0123456789abcdef0   # FILESHARE_ID::FILESHARE_ACCESS_POINT_UPLOADS
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata: { name: media }
spec:
  accessModes: [ReadWriteMany]
  storageClassName: ""
  volumeName: media
  resources: { requests: { storage: 5Gi } }
```

For dynamic provisioning (one access point per PVC) a StorageClass names the file system:
`provisioner: efs.csi.aws.com`, `parameters: { provisioningMode: efs-ap, fileSystemId: <FILESHARE_ID>, directoryPerms: "700" }`.

**GCP** ([Filestore CSI driver](https://cloud.google.com/filestore/docs/csi-driver), GKE add-on): a static
PersistentVolume for an existing instance.

```yaml
apiVersion: v1
kind: PersistentVolume
metadata: { name: media }
spec:
  capacity: { storage: 1Ti }
  accessModes: [ReadWriteMany]
  persistentVolumeReclaimPolicy: Retain
  storageClassName: ""
  csi:
    driver: filestore.csi.storage.gke.io
    volumeHandle: modeInstance/us-central1/example-shared/vol1   # modeInstance/<location>/<instance>/<share>
    volumeAttributes: { ip: 10.0.0.2, volume: vol1 }              # FILESHARE_IP, FILESHARE_SHARE_NAME
```

Without a CSI driver any pod can use the plain NFS volume: `nfs: { server: <FILESHARE_DNS_NAME or FILESHARE_IP>,
path: / (AWS) or /<share> (GCP) }` (no TLS on AWS, so not with `denyNonsecureTransport`).

### In a Helm chart

```yaml
# templates/fileshare.yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: FileShare
metadata:
  name: {{ .Release.Name }}
spec:
  name: {{ .Release.Name }}-{{ .Release.Namespace }}
  provider: {{ .Values.fileshare.provider | default "aws" }}
  networkRef: { name: main }
  {{ .Values.fileshare.provider | default "aws" }}: {{- toYaml .Values.fileshare.cloud | nindent 4 }}
```

The PersistentVolume needs the file system id / IP, which exist only after the XR is ready: create it in a
later release, or use the EFS StorageClass (dynamic provisioning) which needs only the id.

## Connection Secret

`fileshare-<metadata.name>` (or `spec.writeConnectionSecretToRef.name`), written once the file system exists.
No credentials: NFS access is by network (security group / export options) and, on AWS, the file system policy.

| Key | AWS | GCP |
|-----|-----|-----|
| `FILESHARE_ID` | file system id (`fs-…`) | instance id (`projects/…/locations/…/instances/…`) |
| `FILESHARE_DNS_NAME` | `fs-….efs.<region>.amazonaws.com` | — |
| `FILESHARE_IP` | — | the instance's IP |
| `FILESHARE_SHARE_NAME` | — | the file share name (`vol1`) |
| `FILESHARE_MOUNT` | `<dns name>:/` | `<ip>:/<share>` |
| `FILESHARE_ACCESS_POINT_<KEY>` | access point id per `aws.accessPoints` key (upper case, `-` → `_`) | — |
| `FILESHARE_REGION` / `FILESHARE_LOCATION` | `aws.region` | `gcp.location` |

## Deletion

| `deletionPolicy` | While it exists | When the XR is deleted |
|------------------|-----------------|------------------------|
| `Delete` | GCP: deletion protection off | deleted with its data (AWS: mount targets, access points, policies too) |
| `Retain` (default) | GCP: deletion protection on. AWS: EFS has no deletion protection | **left in the cloud** with its data |
| `Force` | GCP: deletion protection off | same as `Delete`: there is nothing to bypass (EFS deletes a file system with data in it) |

EFS has no deletion protection: while the XR exists, `Retain` only changes what happens on XR delete. Someone
with EFS permissions can still delete the file system directly.

To delete a `Retain` file share: set `deletionPolicy: Delete`, wait until the XR is `SYNCED=True`, then delete the
XR. With Helm: `helm upgrade` with the new value, then `helm uninstall`. On AWS a replicated file system is deleted
after its replication configuration; the destination file system stays (it becomes writable).

## Status

| Field | Description |
|-------|-------------|
| `status.message` | `Composed`, `Waiting for NetworkLookup <name>: …`, or the rejection |
| `status.endpoint` | `{address, path}`: the NFS server (AWS DNS name / GCP IP) and the export path |
| `status.aws` | module outputs: `arn`, `id`, `dnsName`, `sizeInBytes`, `mountTargets.<key>` (`id`, `dnsName`, `ipAddress`, `availabilityZoneName`, `networkInterfaceId`), `securityGroupId`, `securityGroupArn`, `accessPoints.<key>` (`id`, `arn`), `replicationConfigurationDestinationFileSystemId` |
| `status.gcp` | module outputs: `instanceId`, `instanceName`, `instanceIpAddress`, `kmsKeyName`, `location`, `shareName`, `mountPoint` |
| `status.guardrails` | Guardrails applied and exceptions used |
