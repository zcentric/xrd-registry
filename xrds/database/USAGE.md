# Database — Usage

## Shared fields

| Field | Required | Default | Description |
|-------|----------|---------|-------------|
| `spec.name` | yes | | Names the database server: the RDS instance / Aurora cluster identifier (cluster instances `<name>-<key>`), the Cloud SQL instance. Lowercase, digits and `-`, 3–63 characters. Immutable. |
| `spec.provider` | yes | | `aws` or `gcp`. Immutable. Needs the matching `spec.aws` / `spec.gcp` block. |
| `spec.engine` | yes | | `postgres`, `mysql` or `mariadb` (AWS RDS only). Immutable. On GCP it picks the block: `gcp.postgresql` or `gcp.mysql`. |
| `spec.aurora` | no | `false` | AWS only: an Aurora cluster (`aws.aurora`) instead of an RDS instance (`aws.instance`). Not with `mariadb`. Immutable. |
| `spec.engineVersion` | no | — | `"16.4"`, `"8.0"`. AWS: `engineVersion` (Aurora MySQL wants its own form, `"8.0.mysql_aurora.3.08.0"`); a created parameter/option group takes its family (`postgres16`, `mysql8.0`) from it. GCP: `databaseVersion` `POSTGRES_16` / `MYSQL_8_0` (required on GCP). |
| `spec.storageGb` | RDS instance: yes¹ | — | AWS instance `allocatedStorage`, GCP `diskSize`. Rejected with Aurora (its storage grows by itself). |
| `spec.highAvailability` | no | — | AWS instance `multiAz`; Aurora: a writer and a reader (`instances: {one: {}, two: {}}`) when `instances` is unset; GCP `availabilityType: REGIONAL` (else `ZONAL`). |
| `spec.databaseName` | no | — | The database created with the server: instance `dbName`, Aurora `databaseName`, GCP `dbName`. |
| `spec.username` | AWS: yes¹ | GCP: `default` | Master user: instance `username`, Aurora `masterUsername`, GCP `userName`. |
| `spec.port` | no | 5432 / 3306 | AWS only (Cloud SQL ports are fixed; set on GCP it is rejected). |
| `spec.backupRetentionDays` | no | — | AWS `backupRetentionPeriod`; GCP: backups on with `retainedBackups` = days (`retentionUnit: COUNT`), `0` turns them off. |
| `spec.maintenanceWindow` | no | — | `{day: sunday, startTime: "05:00"}`, one hour, UTC. AWS `maintenanceWindow` / `preferredMaintenanceWindow` `sun:05:00-sun:06:00`; GCP `maintenanceWindowDay` (1 = Monday) + `maintenanceWindowHour`. |
| `spec.networkRef` | no | — | A [NetworkLookup](../networklookup/USAGE.md) in this namespace. AWS: the lookup's database subnet group if it has one, else a subnet group from its `database` subnets (else `private`); `subnets: <tier>` picks a tier instead. Aurora also puts its security group in that VPC. GCP: private IP on its network (`ipConfiguration.privateNetwork`). Explicit cloud fields win. Waits, keeping what exists, while the lookup isn't ready. |
| `spec.encryptionKeyRef.name` | no | — | A [KeyLookup](../keylookup/USAGE.md) in this namespace: its key fills `encryptionKey.<cloud>`. |
| `spec.encryptionKey.aws` / `.gcp` | no | — | Customer-managed key for storage. AWS: key ARN in the database's region → `kmsKeyId` + `storageEncrypted: true`. GCP: `projects/…/locations/<region>/keyRings/…/cryptoKeys/…` → `encryptionKeyName`. Usually locked by the platform's Guardrail. |
| `spec.tags` | no | `{}` | AWS tags / Cloud SQL user labels. The platform sets `managed-by`, `xr-namespace` and `xr-name`; setting them yourself is rejected. |
| `spec.deletionPolicy` | no | Guardrail default, else `Retain` | See [Deletion](#deletion). |
| `spec.writeConnectionSecretToRef.name` | no | `database-<metadata.name>` | Name of the Secret apps read. See [Connection Secret](#connection-secret). |

¹ Not needed for a replica (`replicateSourceDb`) or a restore from a snapshot.

A cloud field you set wins over the root field it maps from (e.g. `aws.instance.allocatedStorage` over `storageGb`).
Server sizes are not root fields, because they differ per cloud: `aws.instance.instanceClass` (required),
`aws.aurora.clusterInstanceClass` (or per instance), `gcp.<block>.tier`.

## Passwords

The master password (and each GCP `additionalUsers` password) is generated once — 32 characters, letters and
digits; special characters only with `gcp.*.enableRandomPasswordSpecial` or a `COMPLEXITY_DEFAULT` password
policy — and kept in a Secret `database-<metadata.name>-credentials` in the XR's namespace (keys `password`,
`user-<name>`). The database MRs read it from there; it reaches apps through the connection Secret. Passwords
never go in the spec or status: the modules' password inputs are not available.

The first reconcile creates only that Secret; the database follows on the next one. On AWS, set
`manageMasterUserPassword: true` to have RDS keep the password in Secrets Manager instead (the module's default,
**off** in this registry so the password reaches the app): no credentials Secret, the connection Secret then
holds `DATABASE_PASSWORD_SECRET_ARN`, and the `manageMasterUserPasswordRotation` inputs apply.

## `spec.aws`

`region` (required) and one of two blocks, chosen by `spec.aurora`.

### `spec.aws.instance` — RDS instance

Every input of `terraform-aws-modules/rds/aws@7.2.2` (root module and its db_instance, db_subnet_group,
db_parameter_group, db_option_group submodules), camelCased, with the module's types and nesting. These rules
follow the module:

- `createDbParameterGroup` (default `true`) creates a parameter group `<name>` with `parameters` when a family is
  known: `family`, or derived from `engine` + `engineVersion`. Otherwise RDS uses the default group.
- `createDbOptionGroup` (default `true`) creates an option group `<name>` with `options` for MySQL / MariaDB when
  the major version is known (`majorEngineVersion`, or from `engineVersion`); never for PostgreSQL.
- `createDbSubnetGroup` creates a subnet group from `subnetIds`; `networkRef` does the same with the lookup's
  subnets (or uses its database subnet group).
- `createCloudwatchLogGroup: true` creates `/aws/rds/instance/<name>/<log>` for each of `enabledCloudwatchLogsExports`.
- `replicateSourceDb` makes a read replica: no engine, username or password.
- `monitoringRoleArn` is used only with `monitoringInterval` > 0; `performanceInsights*` only with `performanceInsightsEnabled`.
- `dbInstanceRoleAssociations` (feature name → role ARN) become `InstanceRoleAssociation`s.
- `deletionProtection`, `skipFinalSnapshot` and the final snapshot name follow `deletionPolicy` (see [Deletion](#deletion)).

| Field | Type | Module default | Module variable | Description |
|-------|------|----------------|-----------------|-------------|
| `allocatedStorage` | number | — | `allocated_storage` | The allocated storage in gigabytes |
| `allowMajorVersionUpgrade` | boolean | `false` | `allow_major_version_upgrade` | Indicates that major version upgrades are allowed. Changing this parameter does not result in an outage and the change is asynchronously applied as soon as possible |
| `applyImmediately` | boolean | `false` | `apply_immediately` | Specifies whether any database modifications are applied immediately, or during the next maintenance window |
| `autoMinorVersionUpgrade` | boolean | `true` | `auto_minor_version_upgrade` | Indicates that minor engine upgrades will be applied automatically to the DB instance during the maintenance window |
| `availabilityZone` | string | — | `availability_zone` | The Availability Zone of the RDS instance |
| `backupRetentionPeriod` | number | — | `backup_retention_period` | The days to retain backups for |
| `backupWindow` | string | — | `backup_window` | The daily time range (in UTC) during which automated backups are created if they are enabled. Example: '09:46-10:16'. Must not overlap with maintenance_window |
| `blueGreenUpdate` | object | — | `blue_green_update` | Enables low-downtime updates using RDS Blue/Green deployments. |
| `caCertIdentifier` | string | — | `ca_cert_identifier` | Specifies the identifier of the CA certificate for the DB instance |
| `characterSetName` | string | — | `character_set_name` | The character set name to use for DB encoding in Oracle instances. This can't be changed. See Oracle Character Sets Supported in Amazon RDS and Collations and Character Sets for Microsoft SQL Server for more information. This can only be set on creation |
| `cloudwatchLogGroupClass` | string | — | `cloudwatch_log_group_class` | Specified the log class of the log group. Possible values are: STANDARD or INFREQUENT_ACCESS |
| `cloudwatchLogGroupKmsKeyId` | string | — | `cloudwatch_log_group_kms_key_id` | The ARN of the KMS Key to use when encrypting log data |
| `cloudwatchLogGroupRetentionInDays` | number | `7` | `cloudwatch_log_group_retention_in_days` | The number of days to retain CloudWatch logs for the DB instance |
| `cloudwatchLogGroupSkipDestroy` | boolean | — | `cloudwatch_log_group_skip_destroy` | Set to true if you do not wish the log group (and any logs it may contain) to be deleted at destroy time, and instead just remove the log group from the Terraform state |
| `cloudwatchLogGroupTags` | map | — | `cloudwatch_log_group_tags` | Additional tags for the CloudWatch log group(s) |
| `copyTagsToSnapshot` | boolean | `true` | `copy_tags_to_snapshot` | On delete, copy all Instance tags to the final snapshot |
| `createCloudwatchLogGroup` | boolean | `false` | `create_cloudwatch_log_group` | Determines whether a CloudWatch log group is created for each `enabled_cloudwatch_logs_exports` |
| `createDbOptionGroup` | boolean | `true` | `create_db_option_group` | Create a database option group |
| `createDbParameterGroup` | boolean | `true` | `create_db_parameter_group` | Whether to create a database parameter group |
| `createDbSubnetGroup` | boolean | `false` | `create_db_subnet_group` | Whether to create a database subnet group |
| `customIamInstanceProfile` | string | — | `custom_iam_instance_profile` | RDS custom iam instance profile |
| `customerOwnedIpEnabled` | boolean | — | `customer_owned_ip_enabled` | Indicates whether to enable a customer-owned IP address (CoIP) for an RDS on Outposts DB instance |
| `databaseInsightsMode` | string | — | `database_insights_mode` | The mode of Database Insights that is enabled for the instance. Valid values: standard, advanced |
| `dbInstanceRoleAssociations` | map | — | `db_instance_role_associations` | A map of DB instance supported feature name to role association ARNs. |
| `dbInstanceTags` | map | — | `db_instance_tags` | Additional tags for the DB instance |
| `dbName` | string | — | `db_name` | The DB name to create. If omitted, no database is created initially |
| `dbOptionGroupTags` | map | — | `db_option_group_tags` | Additional tags for the DB option group |
| `dbParameterGroupTags` | map | — | `db_parameter_group_tags` | Additional tags for the  DB parameter group |
| `dbSubnetGroupDescription` | string | — | `db_subnet_group_description` | Description of the DB subnet group to create |
| `dbSubnetGroupName` | string | — | `db_subnet_group_name` | Name of DB subnet group. DB instance will be created in the VPC associated with the DB subnet group. If unspecified, will be created in the default VPC |
| `dbSubnetGroupTags` | map | — | `db_subnet_group_tags` | Additional tags for the DB subnet group |
| `dedicatedLogVolume` | boolean | `false` | `dedicated_log_volume` | Use a dedicated log volume (DLV) for the DB instance. Requires Provisioned IOPS. |
| `deleteAutomatedBackups` | boolean | `true` | `delete_automated_backups` | Specifies whether to remove automated backups immediately after the DB instance is deleted |
| `deletionProtection` | boolean | `false` | `deletion_protection` | The database can't be deleted when this value is set to true |
| `domain` | string | — | `domain` | The ID of the Directory Service Active Directory domain to create the instance in |
| `domainAuthSecretArn` | string | — | `domain_auth_secret_arn` | (Optional, but required if domain_fqdn is provided) The ARN for the Secrets Manager secret with the self managed Active Directory credentials for the user joining the domain. Conflicts with domain and domain_iam_role_name. |
| `domainDnsIps` | array | — | `domain_dns_ips` | (Optional, but required if domain_fqdn is provided) The IPv4 DNS IP addresses of your primary and secondary self managed Active Directory domain controllers. Two IP addresses must be provided. If there isn't a secondary domain controller, use the IP address of the primary domain controller for both entries in the list. Conflicts with domain and domain_iam_role_name. |
| `domainFqdn` | string | — | `domain_fqdn` | The fully qualified domain name (FQDN) of the self managed Active Directory domain. Conflicts with domain and domain_iam_role_name. |
| `domainIamRoleName` | string | — | `domain_iam_role_name` | (Required if domain is provided) The name of the IAM role to be used when making API calls to the Directory Service |
| `domainOu` | string | — | `domain_ou` | (Optional, but required if domain_fqdn is provided) The self managed Active Directory organizational unit for your DB instance to join. Conflicts with domain and domain_iam_role_name. |
| `enabledCloudwatchLogsExports` | array | — | `enabled_cloudwatch_logs_exports` | List of log types to enable for exporting to CloudWatch logs. If omitted, no logs will be exported. Valid values (depending on engine): alert, audit, error, general, listener, slowquery, trace, postgresql (PostgreSQL), upgrade (PostgreSQL) |
| `engine` | string | — | `engine` | The database engine to use |
| `engineLifecycleSupport` | string | — | `engine_lifecycle_support` | The life cycle type for this DB instance. This setting applies only to RDS for MySQL and RDS for PostgreSQL. Valid values are `open-source-rds-extended-support`, `open-source-rds-extended-support-disabled`. Default value is `open-source-rds-extended-support`. |
| `engineVersion` | string | — | `engine_version` | The engine version to use |
| `family` | string | — | `family` | The family of the DB parameter group |
| `finalSnapshotIdentifierPrefix` | string | `"final"` | `final_snapshot_identifier_prefix` | The name which is prefixed to the final snapshot on cluster destroy |
| `iamDatabaseAuthenticationEnabled` | boolean | `false` | `iam_database_authentication_enabled` | Specifies whether or not the mappings of AWS Identity and Access Management (IAM) accounts to database accounts are enabled |
| `instanceClass` | string | — | `instance_class` | The instance type of the RDS instance |
| `iops` | number | — | `iops` | The amount of provisioned IOPS. Setting this implies a storage_type of 'io1' or `gp3`. See `notes` for limitations regarding this variable for `gp3` |
| `kmsKeyId` | string | — | `kms_key_id` | The ARN for the KMS encryption key. If creating an encrypted replica, set this to the destination KMS ARN. If storage_encrypted is set to true and kms_key_id is not specified the default KMS key created in your account will be used. Be sure to use the full ARN, not a key alias. |
| `licenseModel` | string | — | `license_model` | License model information for this DB instance. Optional, but required for some DB engines, i.e. Oracle SE1 |
| `maintenanceWindow` | string | — | `maintenance_window` | The window to perform maintenance in. Syntax: 'ddd:hh24:mi-ddd:hh24:mi'. Eg: 'Mon:00:00-Mon:03:00' |
| `majorEngineVersion` | string | — | `major_engine_version` | Specifies the major version of the engine that this option group should be associated with |
| `manageMasterUserPassword` | boolean | `false` | `manage_master_user_password` | Set to true to allow RDS to manage the master user password in Secrets Manager |
| `manageMasterUserPasswordRotation` | boolean | `false` | `manage_master_user_password_rotation` | Whether to manage the master user password rotation. By default, false on creation, rotation is managed by RDS. There is not currently a way to disable this on initial creation even when set to false. Setting this value to false after previously having been set to true will disable automatic rotation. |
| `masterUserPasswordRotateImmediately` | boolean | — | `master_user_password_rotate_immediately` | Specifies whether to rotate the secret immediately or wait until the next scheduled rotation window. |
| `masterUserPasswordRotationAutomaticallyAfterDays` | number | — | `master_user_password_rotation_automatically_after_days` | Specifies the number of days between automatic scheduled rotations of the secret. Either automatically_after_days or schedule_expression must be specified. |
| `masterUserPasswordRotationDuration` | string | — | `master_user_password_rotation_duration` | The length of the rotation window in hours. For example, 3h for a three hour window. |
| `masterUserPasswordRotationScheduleExpression` | string | — | `master_user_password_rotation_schedule_expression` | A cron() or rate() expression that defines the schedule for rotating your secret. Either automatically_after_days or schedule_expression must be specified. |
| `masterUserSecretKmsKeyId` | string | — | `master_user_secret_kms_key_id` | The key ARN, key ID, alias ARN or alias name for the KMS key to encrypt the master user password secret in Secrets Manager.   If not specified, the default KMS key for your Amazon Web Services account is used. |
| `maxAllocatedStorage` | number | `0` | `max_allocated_storage` | Specifies the value for Storage Autoscaling |
| `monitoringInterval` | number | `0` | `monitoring_interval` | The interval, in seconds, between points when Enhanced Monitoring metrics are collected for the DB instance. To disable collecting Enhanced Monitoring metrics, specify 0. The default is 0. Valid Values: 0, 1, 5, 10, 15, 30, 60 |
| `monitoringRoleArn` | string | — | `monitoring_role_arn` | The ARN for the IAM role that permits RDS to send enhanced monitoring metrics to CloudWatch Logs. Must be specified if monitoring_interval is non-zero |
| `multiAz` | boolean | `false` | `multi_az` | Specifies if the RDS instance is multi-AZ |
| `ncharCharacterSetName` | string | — | `nchar_character_set_name` | The national character set is used in the NCHAR, NVARCHAR2, and NCLOB data types for Oracle instances. This can't be changed. |
| `networkType` | string | — | `network_type` | The type of network stack to use |
| `optionGroupDescription` | string | — | `option_group_description` | The description of the option group |
| `optionGroupName` | string | — | `option_group_name` | Name of the option group |
| `optionGroupSkipDestroy` | boolean | — | `option_group_skip_destroy` | Set to true if you do not wish the option group to be deleted at destroy time, and instead just remove the option group from the Terraform state |
| `options` | array | — | `options` | A list of Options to apply |
| `parameterGroupDescription` | string | — | `parameter_group_description` | Description of the DB parameter group to create |
| `parameterGroupName` | string | — | `parameter_group_name` | Name of the DB parameter group to associate or create |
| `parameterGroupSkipDestroy` | boolean | — | `parameter_group_skip_destroy` | Set to true if you do not wish the parameter group to be deleted at destroy time, and instead just remove the parameter group from the Terraform state |
| `parameters` | array | — | `parameters` | A list of DB parameters (map) to apply |
| `performanceInsightsEnabled` | boolean | `false` | `performance_insights_enabled` | Specifies whether Performance Insights are enabled |
| `performanceInsightsKmsKeyId` | string | — | `performance_insights_kms_key_id` | The ARN for the KMS key to encrypt Performance Insights data |
| `performanceInsightsRetentionPeriod` | number | `7` | `performance_insights_retention_period` | The amount of time in days to retain Performance Insights data. Valid values are `7`, `731` (2 years) or a multiple of `31` |
| `port` | string | — | `port` | The port on which the DB accepts connections |
| `publiclyAccessible` | boolean | `false` | `publicly_accessible` | Bool to control if instance is publicly accessible |
| `replicaMode` | string | — | `replica_mode` | Specifies whether the replica is in either mounted or open-read-only mode. This attribute is only supported by Oracle instances. Oracle replicas operate in open-read-only mode unless otherwise specified |
| `replicateSourceDb` | string | — | `replicate_source_db` | Specifies that this resource is a Replicate database, and to use this value as the source database. This correlates to the identifier of another Amazon RDS Database to replicate |
| `restoreToPointInTime` | object | — | `restore_to_point_in_time` | Restore to a point in time (MySQL is NOT supported) |
| `s3Import` | object | — | `s3_import` | Restore from a Percona Xtrabackup in S3 (only MySQL is supported) |
| `skipFinalSnapshot` | boolean | `false` | `skip_final_snapshot` | Determines whether a final DB snapshot is created before the DB instance is deleted. If true is specified, no DBSnapshot is created. If false is specified, a DB snapshot is created before the DB instance is deleted |
| `snapshotIdentifier` | string | — | `snapshot_identifier` | Specifies whether or not to create this database from a snapshot. This correlates to the snapshot ID you'd find in the RDS console, e.g: rds:production-2015-06-26-06-05 |
| `storageEncrypted` | boolean | `true` | `storage_encrypted` | Specifies whether the DB instance is encrypted |
| `storageThroughput` | number | — | `storage_throughput` | Storage throughput value for the DB instance. See `notes` for limitations regarding this variable for `gp3` |
| `storageType` | string | — | `storage_type` | One of 'standard' (magnetic), 'gp2' (general purpose SSD), 'gp3' (new generation of general purpose SSD), or 'io1' (provisioned IOPS SSD). The default is 'io1' if iops is specified, 'gp2' if not. If you specify 'io1' or 'gp3' , you must also include a value for the 'iops' parameter |
| `subnetIds` | array | — | `subnet_ids` | A list of VPC subnet IDs |
| `timezone` | string | — | `timezone` | Time zone of the DB instance. timezone is currently only supported by Microsoft SQL Server. The timezone can only be set on creation. See MSSQL User Guide for more information |
| `upgradeStorageConfig` | boolean | — | `upgrade_storage_config` | Whether to upgrade the storage file system configuration on the read replica. Can only be set with replicate_source_db. |
| `username` | string | — | `username` | Username for the master DB user |
| `vpcSecurityGroupIds` | array | — | `vpc_security_group_ids` | List of VPC security groups to associate |

Not available: `create_db_instance`: XR existence controls creation; `create_monitoring_role`: app XRs don't create IAM roles (the provider would need iam:CreateRole); pass monitoringRoleArn; `db_subnet_group_use_name_prefix`: names are fixed: spec.name names everything; `identifier`: spec.name names the instance; `instance_use_identifier_prefix`: names are fixed: spec.name names everything; `monitoring_role_description`: app XRs don't create IAM roles (the provider would need iam:CreateRole); pass monitoringRoleArn; `monitoring_role_name`: app XRs don't create IAM roles (the provider would need iam:CreateRole); pass monitoringRoleArn; `monitoring_role_permissions_boundary`: app XRs don't create IAM roles (the provider would need iam:CreateRole); pass monitoringRoleArn; `monitoring_role_use_name_prefix`: app XRs don't create IAM roles (the provider would need iam:CreateRole); pass monitoringRoleArn; `option_group_timeouts`: Terraform-only (Crossplane retries; no timeout or dependency settings); `option_group_use_name_prefix`: names are fixed: spec.name names everything; `parameter_group_use_name_prefix`: names are fixed: spec.name names everything; `password_wo`: secrets never go in an XR spec: the platform generates the password into the credentials Secret; `password_wo_version`: secrets never go in an XR spec: the platform generates the password into the credentials Secret; `putin_khuylo`: Terraform-only (Crossplane retries; no timeout or dependency settings); `region`: spec.<cloud>.region, shared by the sub-blocks; `tags`: spec.tags (org tags added by the platform); `timeouts`: Terraform-only (Crossplane retries; no timeout or dependency settings).

### `spec.aws.aurora` — Aurora cluster

Every input of `terraform-aws-modules/rds-aurora/aws@10.4.2`, camelCased. These rules follow the module:

- `instances` (map key → settings) are the cluster instances, `<name>-<key>` unless `identifier` is set; an
  instance's `instanceClass` falls back to `clusterInstanceClass`. `highAvailability: true` gives two when unset.
- `createSecurityGroup` (default `true`) creates a security group `<name>` in `vpcId` (or `networkRef`'s VPC) with
  `securityGroupIngressRules` / `securityGroupEgressRules` (ports default to the cluster port;
  `referencedSecurityGroupId: self` means the group itself). Without a VPC it is rejected: set `networkRef`,
  `vpcId`, or `createSecurityGroup: false` with `vpcSecurityGroupIds`.
- `clusterParameterGroup` / `dbParameterGroup` create the parameter groups (`family` required).
- `endpoints` → `ClusterEndpoint`s; `roleAssociations` → `ClusterRoleAssociation`s; `clusterActivityStream` →
  `ClusterActivityStream` once the cluster exists.
- `autoscalingEnabled` → an Application Auto Scaling target on the reader count (`autoscalingMinCapacity`..`Max`)
  and a target-tracking policy on `predefinedMetricType` (`autoscalingTargetCpu` or `autoscalingTargetConnections`).
- `engineMode: serverless` (v1) takes `scalingConfiguration` and no instances; provisioned clusters take
  `serverlessv2ScalingConfiguration` for `db.serverless` instances.
- `isPrimaryCluster: false` (a global-cluster secondary) sends no database name, username or password.

| Field | Type | Module default | Module variable | Description |
|-------|------|----------------|-----------------|-------------|
| `allocatedStorage` | number | — | `allocated_storage` | The amount of storage in gibibytes (GiB) to allocate to each DB instance in the Multi-AZ DB cluster. (This setting is required to create a Multi-AZ DB cluster) |
| `allowMajorVersionUpgrade` | boolean | `false` | `allow_major_version_upgrade` | Enable to allow major engine version upgrades when changing engine versions. Defaults to `false` |
| `applyImmediately` | boolean | — | `apply_immediately` | Specifies whether any cluster modifications are applied immediately, or during the next maintenance window. Default is `false` |
| `autoMinorVersionUpgrade` | boolean | — | `auto_minor_version_upgrade` | Whether to apply minor engine upgrades automatically to the DB cluster during the maintenance window. Defaults to `true` |
| `autoscalingEnabled` | boolean | `false` | `autoscaling_enabled` | Determines whether autoscaling of the cluster read replicas is enabled |
| `autoscalingMaxCapacity` | number | `2` | `autoscaling_max_capacity` | Maximum number of read replicas permitted when autoscaling is enabled |
| `autoscalingMinCapacity` | number | `0` | `autoscaling_min_capacity` | Minimum number of read replicas permitted when autoscaling is enabled |
| `autoscalingPolicyName` | string | `"target-metric"` | `autoscaling_policy_name` | Autoscaling policy name |
| `autoscalingScaleInCooldown` | number | `300` | `autoscaling_scale_in_cooldown` | Cooldown in seconds before allowing further scaling operations after a scale in |
| `autoscalingScaleOutCooldown` | number | `300` | `autoscaling_scale_out_cooldown` | Cooldown in seconds before allowing further scaling operations after a scale out |
| `autoscalingTargetConnections` | number | `700` | `autoscaling_target_connections` | Average number of connections threshold which will initiate autoscaling. Default value is 70% of db.r4/r5/r6g.large's default max_connections |
| `autoscalingTargetCpu` | number | `70` | `autoscaling_target_cpu` | CPU threshold which will initiate autoscaling |
| `availabilityZones` | array | — | `availability_zones` | List of EC2 Availability Zones for the DB cluster storage where DB cluster instances can be created. RDS automatically assigns 3 AZs if less than 3 AZs are configured, which will show as a difference requiring resource recreation next Terraform apply |
| `backtrackWindow` | number | — | `backtrack_window` | The target backtrack window, in seconds. Only available for `aurora` engine currently. To disable backtracking, set this value to 0. Must be between 0 and 259200 (72 hours) |
| `backupRetentionPeriod` | number | — | `backup_retention_period` | The days to retain backups for |
| `cloudwatchLogGroupClass` | string | — | `cloudwatch_log_group_class` | Specified the log class of the log group. Possible values are: STANDARD or INFREQUENT_ACCESS |
| `cloudwatchLogGroupKmsKeyId` | string | — | `cloudwatch_log_group_kms_key_id` | The ARN of the KMS Key to use when encrypting log data |
| `cloudwatchLogGroupRetentionInDays` | number | `7` | `cloudwatch_log_group_retention_in_days` | The number of days to retain CloudWatch logs for the DB instance |
| `cloudwatchLogGroupSkipDestroy` | boolean | — | `cloudwatch_log_group_skip_destroy` | Set to true if you do not wish the log group (and any logs it may contain) to be deleted at destroy time, and instead just remove the log group from the Terraform state |
| `cloudwatchLogGroupTags` | map | — | `cloudwatch_log_group_tags` | Additional tags for the CloudWatch log group(s) |
| `clusterActivityStream` | object | — | `cluster_activity_stream` | Map of arguments for the created DB cluster activity stream |
| `clusterCaCertIdentifier` | string | — | `cluster_ca_cert_identifier` | The CA certificate identifier to use for the DB cluster's server certificate. Currently only supported for multi-az DB clusters |
| `clusterDbInstanceParameterGroupName` | string | — | `cluster_db_instance_parameter_group_name` | Instance parameter group to associate with all instances of the DB cluster. The `cluster_db_instance_parameter_group_name` is only valid in combination with `allow_major_version_upgrade` |
| `clusterInstanceClass` | string | — | `cluster_instance_class` | The compute and memory capacity of each DB instance in the Multi-AZ DB cluster (not all DB instance classes are available in all AWS Regions, or for all database engines) |
| `clusterMembers` | array | — | `cluster_members` | List of RDS Instances that are a part of this cluster |
| `clusterMonitoringInterval` | number | `0` | `cluster_monitoring_interval` | Interval, in seconds, between points when Enhanced Monitoring metrics are collected for the DB cluster. To turn off collecting Enhanced Monitoring metrics, specify 0. Valid Values: 0, 1, 5, 10, 15, 30, 60 |
| `clusterParameterGroup` | object | — | `cluster_parameter_group` | Map of nested arguments for the created DB cluster parameter group |
| `clusterParameterGroupName` | string | — | `cluster_parameter_group_name` | The name of an existing DB cluster parameter group. Required when `cluster_parameter_group` is not provided (`null`) |
| `clusterPerformanceInsightsEnabled` | boolean | — | `cluster_performance_insights_enabled` | Enables Performance Insights for the RDS Cluster |
| `clusterPerformanceInsightsKmsKeyId` | string | — | `cluster_performance_insights_kms_key_id` | Specifies the KMS Key ID to encrypt Performance Insights data. If not specified, the default RDS KMS key will be used (aws/rds) |
| `clusterPerformanceInsightsRetentionPeriod` | number | — | `cluster_performance_insights_retention_period` | Specifies the amount of time to retain performance insights data for. Defaults to 7 days if Performance Insights are enabled. Valid values are 7, month * 31 (where month is a number of months from 1-23), and 731 |
| `clusterScalabilityType` | string | — | `cluster_scalability_type` | Specifies the scalability mode of the Aurora DB cluster. When set to limitless, the cluster operates as an Aurora Limitless Database. When set to standard (the default), the cluster uses normal DB instance creation. Valid values: limitless, standard |
| `clusterTags` | map | — | `cluster_tags` | A map of tags to add to only the cluster. Used for AWS Instance Scheduler tagging |
| `copyTagsToSnapshot` | boolean | `true` | `copy_tags_to_snapshot` | Copy all Cluster `tags` to snapshots |
| `createCloudwatchLogGroup` | boolean | `false` | `create_cloudwatch_log_group` | Determines whether a CloudWatch log group is created for each `enabled_cloudwatch_logs_exports` |
| `createDbSubnetGroup` | boolean | `false` | `create_db_subnet_group` | Determines whether to create the database subnet group or use existing |
| `createSecurityGroup` | boolean | `true` | `create_security_group` | Determines whether to create security group for RDS cluster |
| `databaseInsightsMode` | string | — | `database_insights_mode` | The mode of Database Insights to enable for the DB cluster. Valid values: standard, advanced |
| `databaseName` | string | — | `database_name` | Name for an automatically created database on cluster creation |
| `dbParameterGroup` | object | — | `db_parameter_group` | Map of nested arguments for the created DB parameter group |
| `dbSubnetGroupName` | string | `""` | `db_subnet_group_name` | The name of the subnet group name (existing or created) |
| `deleteAutomatedBackups` | boolean | — | `delete_automated_backups` | Specifies whether to remove automated backups immediately after the DB cluster is deleted |
| `deletionProtection` | boolean | — | `deletion_protection` | If the DB instance should have deletion protection enabled. The database can't be deleted when this value is set to `true`. The default is `false` |
| `domain` | string | — | `domain` | The ID of the Directory Service Active Directory domain to create the instance in |
| `domainIamRoleName` | string | — | `domain_iam_role_name` | (Required if domain is provided) The name of the IAM role to be used when making API calls to the Directory Service |
| `enableGlobalWriteForwarding` | boolean | — | `enable_global_write_forwarding` | Whether cluster should forward writes to an associated global cluster. Applied to secondary clusters to enable them to forward writes to an `aws_rds_global_cluster`'s primary cluster |
| `enableHttpEndpoint` | boolean | — | `enable_http_endpoint` | Enable HTTP endpoint (data API). Only valid when engine_mode is set to `serverless` |
| `enableLocalWriteForwarding` | boolean | — | `enable_local_write_forwarding` | Whether read replicas can forward write operations to the writer DB instance in the DB cluster. By default, write operations aren't allowed on reader DB instances |
| `enabledCloudwatchLogsExports` | array | — | `enabled_cloudwatch_logs_exports` | Set of log types to export to cloudwatch. If omitted, no logs will be exported. The following log types are supported: `audit`, `error`, `general`, `slowquery`, `postgresql` |
| `endpoints` | map | — | `endpoints` | Map of additional cluster endpoints and their attributes to be created |
| `engine` | string | — | `engine` | The name of the database engine to be used for this DB cluster. Defaults to `aurora`. Valid Values: `aurora`, `aurora-mysql`, `aurora-postgresql` |
| `engineLifecycleSupport` | string | — | `engine_lifecycle_support` | The life cycle type for this DB instance. This setting is valid for cluster types Aurora DB clusters and Multi-AZ DB clusters. Valid values are `open-source-rds-extended-support`, `open-source-rds-extended-support-disabled`. Default value is `open-source-rds-extended-support` |
| `engineMode` | string | `"provisioned"` | `engine_mode` | The database engine mode. Valid values: `global`, `multimaster`, `parallelquery`, `provisioned`, `serverless`. Defaults to: `provisioned` |
| `engineVersion` | string | — | `engine_version` | The database engine version. Updating this argument results in an outage |
| `finalSnapshotIdentifier` | string | — | `final_snapshot_identifier` | The name of your final DB snapshot when this DB cluster is deleted. If omitted, no final snapshot will be made |
| `globalClusterIdentifier` | string | — | `global_cluster_identifier` | The global cluster identifier specified on `aws_rds_global_cluster` |
| `iamDatabaseAuthenticationEnabled` | boolean | — | `iam_database_authentication_enabled` | Specifies whether or not mappings of AWS Identity and Access Management (IAM) accounts to database accounts is enabled |
| `instances` | map | — | `instances` | Map of cluster instances and any specific/overriding attributes to be created |
| `iops` | number | — | `iops` | The amount of Provisioned IOPS (input/output operations per second) to be initially allocated for each DB instance in the Multi-AZ DB cluster |
| `isPrimaryCluster` | boolean | `true` | `is_primary_cluster` | Determines whether cluster is primary cluster with writer instance (set to `false` for global cluster and replica clusters) |
| `kmsKeyId` | string | — | `kms_key_id` | The ARN for the KMS encryption key. When specifying `kms_key_id`, `storage_encrypted` needs to be set to `true` |
| `manageMasterUserPassword` | boolean | `false` | `manage_master_user_password` | Set to true to allow RDS to manage the master user password in Secrets Manager. Cannot be set if `master_password_wo` is provided |
| `manageMasterUserPasswordRotation` | boolean | `false` | `manage_master_user_password_rotation` | Whether to manage the master user password rotation. By default, false on creation, rotation is managed by RDS. There is not currently a way to disable this on initial creation even when set to false. Setting this value to false after previously having been set to true will disable automatic rotation |
| `masterUserPasswordRotateImmediately` | boolean | — | `master_user_password_rotate_immediately` | Specifies whether to rotate the secret immediately or wait until the next scheduled rotation window |
| `masterUserPasswordRotationAutomaticallyAfterDays` | number | — | `master_user_password_rotation_automatically_after_days` | Specifies the number of days between automatic scheduled rotations of the secret. Either `master_user_password_rotation_automatically_after_days` or `master_user_password_rotation_schedule_expression` must be specified |
| `masterUserPasswordRotationDuration` | string | — | `master_user_password_rotation_duration` | The length of the rotation window in hours. For example, 3h for a three hour window |
| `masterUserPasswordRotationScheduleExpression` | string | — | `master_user_password_rotation_schedule_expression` | A cron() or rate() expression that defines the schedule for rotating your secret. Either `master_user_password_rotation_automatically_after_days` or `master_user_password_rotation_schedule_expression` must be specified |
| `masterUserSecretKmsKeyId` | string | — | `master_user_secret_kms_key_id` | The Amazon Web Services KMS key identifier is the key ARN, key ID, alias ARN, or alias name for the KMS key |
| `masterUsername` | string | — | `master_username` | Username for the master DB user. Required unless `snapshot_identifier` or `replication_source_identifier` is provided or unless a `global_cluster_identifier` is provided when the cluster is the secondary cluster of a global database |
| `monitoringRoleArn` | string | `""` | `monitoring_role_arn` | IAM role used by RDS to send enhanced monitoring metrics to CloudWatch |
| `networkType` | string | — | `network_type` | The type of network stack to use (IPV4 or DUAL) |
| `port` | string | — | `port` | The port on which the DB accepts connections |
| `predefinedMetricType` | string | `"RDSReaderAverageCPUUtilization"` | `predefined_metric_type` | The metric type to scale on. Valid values are `RDSReaderAverageCPUUtilization` and `RDSReaderAverageDatabaseConnections` |
| `preferredBackupWindow` | string | — | `preferred_backup_window` | Daily time range during which automated backups are created if automated backups are enabled using the BackupRetentionPeriod parameter.Time in UTC. |
| `preferredMaintenanceWindow` | string | — | `preferred_maintenance_window` | Weekly time range during which system maintenance can occur, in (UTC) e.g., `wed:04:00-wed:04:30` |
| `replicationSourceIdentifier` | string | — | `replication_source_identifier` | ARN of a source DB cluster or DB instance if this DB cluster is to be created as a Read Replica |
| `restoreToPointInTime` | object | — | `restore_to_point_in_time` | Map of nested attributes for cloning Aurora cluster |
| `roleAssociations` | map | — | `role_associations` | Map of IAM roles and supported feature names to associate with the cluster |
| `s3Import` | object | — | `s3_import` | Configuration map used to restore from a Percona Xtrabackup in S3 (only MySQL is supported) |
| `scalingConfiguration` | object | — | `scaling_configuration` | Map of nested attributes with scaling properties. Only valid when `engine_mode` is set to `serverless` |
| `securityGroupDescription` | string | — | `security_group_description` | The description of the security group. If value is set to empty string it will contain cluster name in the description |
| `securityGroupEgressRules` | map | — | `security_group_egress_rules` | Map of security group egress rules to add to the security group created |
| `securityGroupIngressRules` | map | — | `security_group_ingress_rules` | Map of security group ingress rules to add to the security group created |
| `securityGroupName` | string | `""` | `security_group_name` | The security group name. Default value is (`var.name`) |
| `securityGroupTags` | map | — | `security_group_tags` | Additional tags for the security group |
| `serverlessv2ScalingConfiguration` | object | — | `serverlessv2_scaling_configuration` | Map of nested attributes with serverless v2 scaling properties. Only valid when `engine_mode` is set to `provisioned` |
| `skipFinalSnapshot` | boolean | `false` | `skip_final_snapshot` | Determines whether a final snapshot is created before the cluster is deleted. If true is specified, no snapshot is created |
| `snapshotIdentifier` | string | — | `snapshot_identifier` | Specifies whether or not to create this cluster from a snapshot. You can use either the name or ARN when specifying a DB cluster snapshot, or the ARN when specifying a DB snapshot |
| `sourceRegion` | string | — | `source_region` | The source region for an encrypted replica DB cluster |
| `storageEncrypted` | boolean | `true` | `storage_encrypted` | Specifies whether the DB cluster is encrypted. The default is `true` |
| `storageType` | string | — | `storage_type` | Determines the storage type for the DB cluster. Optional for Single-AZ, required for Multi-AZ DB clusters. Valid values for Single-AZ: `aurora`, `""` (default, both refer to Aurora Standard), `aurora-iopt1` (Aurora I/O Optimized). Valid values for Multi-AZ: `io1` (default) |
| `subnets` | array | — | `subnets` | List of subnet IDs used by database subnet group created |
| `vpcId` | string | `""` | `vpc_id` | ID of the VPC where to create security group |
| `vpcSecurityGroupIds` | array | — | `vpc_security_group_ids` | List of VPC security groups to associate to the cluster in addition to the security group created |

Not available: `cluster_timeouts`: Terraform-only (Crossplane retries; no timeout or dependency settings); `cluster_use_name_prefix`: names are fixed: spec.name names everything; `create`: XR existence controls creation; `create_monitoring_role`: app XRs don't create IAM roles (the provider would need iam:CreateRole); pass monitoringRoleArn; `iam_role_description`: app XRs don't create IAM roles (the provider would need iam:CreateRole); pass monitoringRoleArn; `iam_role_max_session_duration`: app XRs don't create IAM roles (the provider would need iam:CreateRole); pass monitoringRoleArn; `iam_role_name`: app XRs don't create IAM roles (the provider would need iam:CreateRole); pass monitoringRoleArn; `iam_role_path`: app XRs don't create IAM roles (the provider would need iam:CreateRole); pass monitoringRoleArn; `iam_role_permissions_boundary`: app XRs don't create IAM roles (the provider would need iam:CreateRole); pass monitoringRoleArn; `iam_role_use_name_prefix`: app XRs don't create IAM roles (the provider would need iam:CreateRole); pass monitoringRoleArn; `instance_timeouts`: Terraform-only (Crossplane retries; no timeout or dependency settings); `instances_use_identifier_prefix`: names are fixed: spec.name names everything; `master_password_wo`: secrets never go in an XR spec: the platform generates the password into the credentials Secret; `master_password_wo_version`: secrets never go in an XR spec: the platform generates the password into the credentials Secret; `name`: spec.name names the cluster; `putin_khuylo`: Terraform-only (Crossplane retries; no timeout or dependency settings); `region`: spec.<cloud>.region, shared by the sub-blocks; `security_group_use_name_prefix`: names are fixed: spec.name names everything; `shard_group`: provider-aws-rds v2.10.0 has no ShardGroup MR; `tags`: spec.tags (org tags added by the platform).

## `spec.gcp`

`region` (default `us-central1`) and the block `spec.engine` picks. Instances are created in the registry setting
`gcpProject` (chart value `gcp.project`), else the ProviderConfig's project.

### `spec.gcp.postgresql` / `spec.gcp.mysql` — Cloud SQL

Every input of `terraform-google-modules/sql-db/google@28.4.0`'s `postgresql` / `mysql` submodule, camelCased.
These rules follow the module:

- `enableDefaultDb` (default `true`) creates database `dbName` (default `default`); `additionalDatabases` more.
- `enableDefaultUser` (default `true`) creates user `userName` (default `default`) with the generated password;
  `additionalUsers` more, each with its own generated password (`user-<name>` in the credentials Secret). MySQL
  users take `host` (default `userHost`, `%`) and `type`.
- `iamUsers` → IAM database users (`CLOUD_IAM_SERVICE_ACCOUNT` for service-account emails, else `type` or
  `CLOUD_IAM_USER`); `databaseIntegrationRoles` → project roles for the instance's service account, once known.
- `readReplicas` → replica instances `<name>-replica<readReplicaNameSuffix><name>` (or `nameOverride`) in the
  zone's region, settings falling back to the primary's.
- `backupConfiguration`: with `availabilityType: REGIONAL` backups and point-in-time recovery (PostgreSQL) or
  binary logging (MySQL) are turned on, as the module does.
- `insightsConfig` set → Query Insights on. `connectorEnforcement: true` → `REQUIRED`.
- `deletionProtection`, `deletionProtectionEnabled` and `finalBackupConfig` follow `deletionPolicy` (see [Deletion](#deletion)).

PostgreSQL:

| Field | Type | Module default | Module variable | Description |
|-------|------|----------------|-----------------|-------------|
| `activationPolicy` | string | `"ALWAYS"` | `activation_policy` | The activation policy for the Cloud SQL instance.Can be either `ALWAYS`, `NEVER` or `ON_DEMAND`. |
| `additionalDatabases` | array | — | `additional_databases` | A list of databases to be created in your cluster |
| `additionalUsers` | array | — | `additional_users` | A list of users to be created in your cluster. A random password would be set for the user if the `random_password` variable is set. |
| `availabilityType` | string | `"ZONAL"` | `availability_type` | The availability type for the Cloud SQL instance.This is only used to set up high availability for the PostgreSQL instance. Can be either `ZONAL` or `REGIONAL`. |
| `backupConfiguration` | object | — | `backup_configuration` | The backup_configuration settings subblock for the database settings |
| `connectionPoolConfig` | object | — | `connection_pool_config` | Manager connection pooling configuration |
| `connectorEnforcement` | boolean | `false` | `connector_enforcement` | Enforce that clients use the connector library |
| `dataCacheEnabled` | boolean | `false` | `data_cache_enabled` | Whether data cache is enabled for the instance. Defaults to false. Feature is only available for ENTERPRISE_PLUS tier and supported database_versions |
| `dataDiskProvisionedIops` | number | — | `data_disk_provisioned_iops` | Provisioned number of I/O operations per second for the data disk. Only used for HYPERDISK_BALANCED. |
| `dataDiskProvisionedThroughput` | number | — | `data_disk_provisioned_throughput` | Provisioned throughput measured in MiB per second for the data disk. Only used for HYPERDISK_BALANCED. |
| `databaseDeletionPolicy` | string | — | `database_deletion_policy` | The deletion policy for the database. Setting ABANDON allows the resource to be abandoned rather than deleted. This is useful for Postgres, where databases cannot be deleted from the API if there are users other than cloudsqlsuperuser with access. Possible values are: "ABANDON". |
| `databaseFlags` | array | — | `database_flags` | The database flags for the Cloud SQL instance. See [more details](https://cloud.google.com/sql/docs/postgres/flags) |
| `databaseIntegrationRoles` | array | — | `database_integration_roles` | The roles required by default database instance service account for integration with GCP services |
| `databaseVersion` | string | `""` | `database_version` | The database version to use. Can be 9_6, 14, 15, 16, 17. |
| `dbCharset` | string | `""` | `db_charset` | The charset for the default database |
| `dbCollation` | string | `""` | `db_collation` | The collation for the default database. Example: 'en_US.UTF8' |
| `dbName` | string | `"default"` | `db_name` | The name of the default database to create. This should be unique per Cloud SQL instance. |
| `deletionProtection` | boolean | — | `deletion_protection` | Used to block Terraform from deleting a SQL Instance. |
| `deletionProtectionEnabled` | boolean | — | `deletion_protection_enabled` | Enables protection of an Cloud SQL instance from accidental deletion across all surfaces (API, gcloud, Cloud Console and Terraform). |
| `denyMaintenancePeriod` | array | — | `deny_maintenance_period` | The Deny Maintenance Period fields to prevent automatic maintenance from occurring during a 90-day time period. List accepts only one value. See [more details](https://cloud.google.com/sql/docs/postgres/maintenance) |
| `diskAutoresize` | boolean | `true` | `disk_autoresize` | Configuration to increase storage size. |
| `diskAutoresizeLimit` | number | `0` | `disk_autoresize_limit` | The maximum size to which storage can be auto increased. |
| `diskSize` | number | `10` | `disk_size` | The disk size (in GB) for the Cloud SQL instance. |
| `diskType` | string | `"PD_SSD"` | `disk_type` | The disk type for the Cloud SQL instance. |
| `edition` | string | — | `edition` | The edition of the Cloud SQL instance, can be ENTERPRISE or ENTERPRISE_PLUS. |
| `enableDataplexIntegration` | boolean | `false` | `enable_dataplex_integration` | Enable database Dataplex integration |
| `enableDefaultDb` | boolean | `true` | `enable_default_db` | Enable or disable the creation of the default database |
| `enableDefaultUser` | boolean | `true` | `enable_default_user` | Enable or disable the creation of the default user |
| `enableGoogleMlIntegration` | boolean | `false` | `enable_google_ml_integration` | Enable database ML integration |
| `enableRandomPasswordSpecial` | boolean | `false` | `enable_random_password_special` | Enable special characters in generated random passwords. |
| `encryptionKeyName` | string | — | `encryption_key_name` | The full path to the encryption key used for the CMEK disk encryption |
| `failoverDrReplicaName` | string | — | `failover_dr_replica_name` | If the instance is a primary instance, then this field identifies the disaster recovery (DR) replica. The standard format of this field is "your-project:your-instance". You can also set this field to "your-instance", but cloud SQL backend will convert it to the aforementioned standard format. |
| `finalBackupConfig` | object | — | `final_backup_config` | The final_backup_config settings for the database. |
| `followGaeApplication` | string | — | `follow_gae_application` | A Google App Engine application whose zone to remain in. Must be in the same region as this instance. |
| `iamUsers` | array | — | `iam_users` | A list of IAM users to be created in your CloudSQL instance. iam.users.type can be CLOUD_IAM_USER, CLOUD_IAM_SERVICE_ACCOUNT, CLOUD_IAM_GROUP and is required for type CLOUD_IAM_GROUP (IAM groups) |
| `insightsConfig` | object | — | `insights_config` | The insights_config settings for the database. |
| `instanceType` | string | `"CLOUD_SQL_INSTANCE"` | `instance_type` | The type of the instance. The supported values are SQL_INSTANCE_TYPE_UNSPECIFIED, CLOUD_SQL_INSTANCE, ON_PREMISES_INSTANCE and READ_REPLICA_INSTANCE. Set to READ_REPLICA_INSTANCE if master_instance_name value is provided |
| `ipConfiguration` | object | — | `ip_configuration` | The ip configuration for the Cloud SQL instances. |
| `maintenanceVersion` | string | — | `maintenance_version` | The current software version on the instance. This attribute can not be set during creation. Refer to available_maintenance_versions attribute to see what maintenance_version are available for upgrade. When this attribute gets updated, it will cause an instance restart. Setting a maintenance_version value that is older than the current one on the instance will be ignored |
| `maintenanceWindowDay` | number | `1` | `maintenance_window_day` | The day of week (1-7) for the Cloud SQL instance maintenance. |
| `maintenanceWindowHour` | number | `23` | `maintenance_window_hour` | The hour of day (0-23) maintenance window for the Cloud SQL instance maintenance. |
| `maintenanceWindowUpdateTrack` | string | `"canary"` | `maintenance_window_update_track` | The update track of maintenance window for the Cloud SQL instance maintenance.Can be either `canary` or `stable`. |
| `masterInstanceName` | string | — | `master_instance_name` | Name of the master instance if this is a failover replica. Required for creating failover replica instance. Not needed for master instance. When removed, next terraform apply will promote this failover failover replica instance as master instance |
| `passwordValidationPolicyConfig` | object | — | `password_validation_policy_config` | The password validation policy settings for the database instance. |
| `pricingPlan` | string | `"PER_USE"` | `pricing_plan` | The pricing plan for the Cloud SQL instance. |
| `readReplicaDeletionProtection` | boolean | `false` | `read_replica_deletion_protection` | Used to block Terraform from deleting replica SQL Instances. |
| `readReplicaDeletionProtectionEnabled` | boolean | `false` | `read_replica_deletion_protection_enabled` | Enables protection of replica instance from accidental deletion across all surfaces (API, gcloud, Cloud Console and Terraform). |
| `readReplicaNameSuffix` | string | `""` | `read_replica_name_suffix` | The optional suffix to add to the read instance name |
| `readReplicas` | array | — | `read_replicas` | List of read replicas to create. Encryption key is required for replica in different region. For replica in same region as master set encryption_key_name = null |
| `retainBackupsOnDelete` | boolean | `false` | `retain_backups_on_delete` | When this parameter is set to true, Cloud SQL retains backups of the instance even after the instance is deleted. The ON_DEMAND backup will be retained until customer deletes the backup or the project. The AUTOMATED backup will be retained based on the backups retention setting. |
| `secondaryZone` | string | — | `secondary_zone` | The preferred zone for the replica instance, it should be something like: `us-central1-a`, `us-east1-c`. |
| `tier` | string | `"db-f1-micro"` | `tier` | The tier for the Cloud SQL instance, for ADC its default value will be db-perf-optimized-N-8 which is tier value for edition ENTERPRISE_PLUS, if user wants to change the edition, they should chose compatible tier. |
| `userDeletionPolicy` | string | — | `user_deletion_policy` | The deletion policy for the user. Setting ABANDON allows the resource to be abandoned rather than deleted. This is useful for Postgres, where users cannot be deleted from the API if they have been granted SQL roles. Possible values are: "ABANDON". |
| `userLabels` | map | — | `user_labels` | The key/value labels for the Cloud SQL instances. |
| `userName` | string | `"default"` | `user_name` | The name of the default user |
| `zone` | string | — | `zone` | The zone for the Cloud SQL instance, it should be something like: `us-central1-a`, `us-east1-c`. |

Not available: `create_kms_key_handle`: provider-gcp-kms v3.2.0 has no KeyHandle MR; `create_timeout`: Terraform-only (Crossplane retries; no timeout or dependency settings); `delete_timeout`: Terraform-only (Crossplane retries; no timeout or dependency settings); `kms_key_handle_name`: provider-gcp-kms v3.2.0 has no KeyHandle MR; `module_depends_on`: Terraform-only (Crossplane retries; no timeout or dependency settings); `name`: spec.name names the instance; `project_id`: the provider's project (setting gcpProject), like the AWS account; `random_instance_name`: names are fixed: spec.name names everything; `region`: spec.gcp.region, shared by the sub-blocks; `root_password`: secrets never go in an XR spec: the platform generates the password into the credentials Secret; `update_timeout`: Terraform-only (Crossplane retries; no timeout or dependency settings); `use_autokey`: provider-gcp-kms v3.2.0 has no KeyHandle MR (Cloud KMS Autokey); use encryptionKeyName; `user_password`: secrets never go in an XR spec: the platform generates the password into the credentials Secret.

MySQL:

| Field | Type | Module default | Module variable | Description |
|-------|------|----------------|-----------------|-------------|
| `activationPolicy` | string | `"ALWAYS"` | `activation_policy` | The activation policy for the master instance. Can be either `ALWAYS`, `NEVER` or `ON_DEMAND`. |
| `additionalDatabases` | array | — | `additional_databases` | A list of databases to be created in your cluster |
| `additionalUsers` | array | — | `additional_users` | A list of users to be created in your cluster. A random password would be set for the user if the `random_password` variable is set. |
| `autoUpgradeEnabled` | boolean | — | `auto_upgrade_enabled` | Enables Automatic Version Upgrade for MYSQL_8_0 based minor versions. The database_version must be MYSQL_8_0_35 or higher. Once enabled, this cannot be unset. |
| `availabilityType` | string | `"REGIONAL"` | `availability_type` | The availability type for the master instance. Can be either `REGIONAL` or `null`. |
| `backupConfiguration` | object | — | `backup_configuration` | The backup_configuration settings subblock for the database settings |
| `connectionPoolConfig` | object | — | `connection_pool_config` | Manager connection pooling configuration |
| `connectorEnforcement` | boolean | `false` | `connector_enforcement` | Enforce that clients use the connector library |
| `dataCacheEnabled` | boolean | `false` | `data_cache_enabled` | Whether data cache is enabled for the instance. Defaults to false. Feature is only available for ENTERPRISE_PLUS tier and supported database_versions |
| `dataDiskProvisionedIops` | number | — | `data_disk_provisioned_iops` | Provisioned number of I/O operations per second for the data disk. Only used for HYPERDISK_BALANCED. |
| `dataDiskProvisionedThroughput` | number | — | `data_disk_provisioned_throughput` | Provisioned throughput measured in MiB per second for the data disk. Only used for HYPERDISK_BALANCED. |
| `databaseFlags` | array | — | `database_flags` | List of Cloud SQL flags that are applied to the database server. See [more details](https://cloud.google.com/sql/docs/mysql/flags) |
| `databaseIntegrationRoles` | array | — | `database_integration_roles` | The roles required by default database instance service account for integration with GCP services |
| `databaseVersion` | string | `""` | `database_version` | The database version to use |
| `dbCharset` | string | `""` | `db_charset` | The charset for the default database |
| `dbCollation` | string | `""` | `db_collation` | The collation for the default database. Example: 'utf8_general_ci' |
| `dbName` | string | `"default"` | `db_name` | The name of the default database to create. This should be unique per Cloud SQL instance. |
| `deletionProtection` | boolean | — | `deletion_protection` | Used to block Terraform from deleting a SQL Instance. |
| `deletionProtectionEnabled` | boolean | — | `deletion_protection_enabled` | Enables protection of an instance from accidental deletion across all surfaces (API, gcloud, Cloud Console and Terraform). |
| `denyMaintenancePeriod` | array | — | `deny_maintenance_period` | The Deny Maintenance Period fields to prevent automatic maintenance from occurring during a 90-day time period. List accepts only one value. See [more details](https://cloud.google.com/sql/docs/mysql/maintenance) |
| `diskAutoresize` | boolean | `true` | `disk_autoresize` | Configuration to increase storage size |
| `diskAutoresizeLimit` | number | `0` | `disk_autoresize_limit` | The maximum size to which storage can be auto increased. |
| `diskSize` | number | `10` | `disk_size` | The disk size (in GB) for the master instance |
| `diskType` | string | `"PD_SSD"` | `disk_type` | The disk type for the master instance. |
| `edition` | string | — | `edition` | The edition of the instance, can be ENTERPRISE or ENTERPRISE_PLUS. |
| `enableDataplexIntegration` | boolean | `false` | `enable_dataplex_integration` | Enable database Dataplex integration |
| `enableDefaultDb` | boolean | `true` | `enable_default_db` | Enable or disable the creation of the default database |
| `enableDefaultUser` | boolean | `true` | `enable_default_user` | Enable or disable the creation of the default user |
| `enableGoogleMlIntegration` | boolean | `false` | `enable_google_ml_integration` | Enable database ML integration |
| `enableRandomPasswordSpecial` | boolean | `false` | `enable_random_password_special` | Enable special characters in generated random passwords. |
| `encryptionKeyName` | string | — | `encryption_key_name` | The full path to the encryption key used for the CMEK disk encryption |
| `failoverDrReplicaName` | string | — | `failover_dr_replica_name` | If the instance is a primary instance, then this field identifies the disaster recovery (DR) replica. The standard format of this field is "your-project:your-instance". You can also set this field to "your-instance", but cloud SQL backend will convert it to the aforementioned standard format. |
| `finalBackupConfig` | object | — | `final_backup_config` | The final_backup_config settings for the database. |
| `followGaeApplication` | string | — | `follow_gae_application` | A Google App Engine application whose zone to remain in. Must be in the same region as this instance. |
| `iamUsers` | array | — | `iam_users` | A list of IAM users to be created in your CloudSQL instance. iam.users.type can be CLOUD_IAM_USER, CLOUD_IAM_SERVICE_ACCOUNT, CLOUD_IAM_GROUP and is required for type CLOUD_IAM_GROUP (IAM groups) |
| `insightsConfig` | object | — | `insights_config` | The insights_config settings for the database. |
| `instanceType` | string | — | `instance_type` | Users can upgrade a read replica instance to a stand-alone Cloud SQL instance with the help of instance_type. To promote, users have to set the instance_type property as CLOUD_SQL_INSTANCE and remove/unset master_instance_name and replica_configuration from instance configuration. This operation might cause your instance to restart. |
| `ipConfiguration` | object | — | `ip_configuration` | The ip_configuration settings subblock |
| `maintenanceVersion` | string | — | `maintenance_version` | The current software version on the instance. This attribute can not be set during creation. Refer to available_maintenance_versions attribute to see what maintenance_version are available for upgrade. When this attribute gets updated, it will cause an instance restart. Setting a maintenance_version value that is older than the current one on the instance will be ignored |
| `maintenanceWindowDay` | number | `1` | `maintenance_window_day` | The day of week (1-7) for the master instance maintenance. |
| `maintenanceWindowHour` | number | `23` | `maintenance_window_hour` | The hour of day (0-23) maintenance window for the master instance maintenance. |
| `maintenanceWindowUpdateTrack` | string | `"canary"` | `maintenance_window_update_track` | The update track of maintenance window for the master instance maintenance. Can be either `canary` or `stable`. |
| `masterInstanceName` | string | — | `master_instance_name` | The name of the existing instance that will act as the master in the replication setup. |
| `passwordValidationPolicyConfig` | object | — | `password_validation_policy_config` | The password validation policy settings for the database instance. |
| `pricingPlan` | string | `"PER_USE"` | `pricing_plan` | The pricing plan for the master instance. |
| `readReplicaDeletionProtection` | boolean | `false` | `read_replica_deletion_protection` | Used to block Terraform from deleting replica SQL Instances. |
| `readReplicaDeletionProtectionEnabled` | boolean | `false` | `read_replica_deletion_protection_enabled` | Enables protection of a read replica from accidental deletion across all surfaces (API, gcloud, Cloud Console and Terraform). |
| `readReplicaNameSuffix` | string | `""` | `read_replica_name_suffix` | The optional suffix to add to the read instance name |
| `readReplicas` | array | — | `read_replicas` | List of read replicas to create. Encryption key is required for replica in different region. For replica in same region as master set encryption_key_name = null |
| `replicaDatabaseVersion` | string | `""` | `replica_database_version` | The read replica database version to use. This var should only be used during a database update. The update sequence 1. read-replica 2. master, setting this to an updated version will cause the replica to update, then you may update the master with the var database_version and remove this field after update is complete |
| `retainBackupsOnDelete` | boolean | `false` | `retain_backups_on_delete` | When this parameter is set to true, Cloud SQL retains backups of the instance even after the instance is deleted. The ON_DEMAND backup will be retained until customer deletes the backup or the project. The AUTOMATED backup will be retained based on the backups retention setting. |
| `secondaryZone` | string | — | `secondary_zone` | The preferred zone for the secondary/failover instance, it should be something like: `us-central1-a`, `us-east1-c`. |
| `tier` | string | `"db-n1-standard-1"` | `tier` | The tier for the master instance, for ADC its default value will be db-perf-optimized-N-8 which is tier value for edition ENTERPRISE_PLUS, if user wants to change the edition, they should chose compatible tier. |
| `userDeletionPolicy` | string | — | `user_deletion_policy` | The deletion policy for the user. Setting ABANDON allows the resource to be abandoned rather than deleted. This is useful for Postgres, where users cannot be deleted from the API if they have been granted SQL roles. Possible values are: "ABANDON". |
| `userHost` | string | `"%"` | `user_host` | The host for the default user |
| `userLabels` | map | — | `user_labels` | The key/value labels for the master instances. |
| `userName` | string | `"default"` | `user_name` | The name of the default user |
| `zone` | string | — | `zone` | The zone for the master instance, it should be something like: `us-central1-a`, `us-east1-c`. |

Not available: `create_timeout`: Terraform-only (Crossplane retries; no timeout or dependency settings); `delete_timeout`: Terraform-only (Crossplane retries; no timeout or dependency settings); `module_depends_on`: Terraform-only (Crossplane retries; no timeout or dependency settings); `name`: spec.name names the instance; `project_id`: the provider's project (setting gcpProject), like the AWS account; `random_instance_name`: names are fixed: spec.name names everything; `region`: spec.gcp.region, shared by the sub-blocks; `root_password`: secrets never go in an XR spec: the platform generates the password into the credentials Secret; `update_timeout`: Terraform-only (Crossplane retries; no timeout or dependency settings); `user_password`: secrets never go in an XR spec: the platform generates the password into the credentials Secret.

## Examples

### Minimal (AWS RDS instance)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Database
metadata:
  name: orders
  namespace: default
spec:
  name: example-orders
  provider: aws
  engine: postgres
  engineVersion: "16.4"
  storageGb: 20
  databaseName: app
  username: app
  aws:
    region: us-east-1
    instance:
      instanceClass: db.t4g.micro
```

### Full (AWS RDS instance)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Database
metadata:
  name: billing
  namespace: default
spec:
  name: example-billing
  provider: aws
  engine: mysql
  engineVersion: "8.0.39"
  storageGb: 50
  highAvailability: true
  databaseName: billing
  username: billing
  port: 3307
  backupRetentionDays: 14
  maintenanceWindow: { day: sunday, startTime: "05:00" }
  deletionPolicy: Delete
  tags:
    team: payments
  networkRef:
    name: main              # a NetworkLookup in this namespace
  aws:
    region: us-east-1
    instance:
      instanceClass: db.t4g.small
      storageType: gp3
      maxAllocatedStorage: 200
      iamDatabaseAuthenticationEnabled: true
      performanceInsightsEnabled: true
      enabledCloudwatchLogsExports: [error, slowquery]
      createCloudwatchLogGroup: true
      cloudwatchLogGroupRetentionInDays: 30
      parameters:
      - { name: character_set_server, value: utf8mb4 }
      - { name: slow_query_log, value: "1" }
      options:
      - optionName: MARIADB_AUDIT_PLUGIN
        optionSettings:
        - { name: SERVER_AUDIT_EVENTS, value: CONNECT }
      dbInstanceTags:
        tier: primary
```

### Aurora

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Database
metadata:
  name: catalog
  namespace: default
spec:
  name: example-catalog
  provider: aws
  engine: postgres
  aurora: true
  engineVersion: "16.4"
  databaseName: app
  username: app
  highAvailability: true      # a writer and a reader
  networkRef:
    name: main                # a NetworkLookup in this namespace: subnet group + security group in its VPC
  aws:
    region: us-east-1
    aurora:
      clusterInstanceClass: db.r6g.large
```

### Aurora, full

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Database
metadata:
  name: search
  namespace: default
spec:
  name: example-search
  provider: aws
  engine: mysql
  aurora: true
  engineVersion: "8.0.mysql_aurora.3.08.0"
  databaseName: search
  username: search
  backupRetentionDays: 7
  maintenanceWindow: { day: saturday, startTime: "03:00" }
  deletionPolicy: Force
  tags:
    team: search
  networkRef:
    name: main
  aws:
    region: us-east-1
    aurora:
      clusterInstanceClass: db.r6g.large
      instances:
        writer: { promotionTier: 0 }
        reader: { instanceClass: db.r6g.xlarge, promotionTier: 1 }
      endpoints:
        analytics: { identifier: example-search-analytics, type: READER, staticMembers: [example-search-reader] }
      securityGroupIngressRules:
        vpc: { cidrIpv4: 10.0.0.0/16, description: from the VPC }
      clusterParameterGroup:
        family: aurora-mysql8.0
        parameters:
        - { name: character_set_server, value: utf8mb4, applyMethod: pending-reboot }
      enabledCloudwatchLogsExports: [audit, error]
      createCloudwatchLogGroup: true
      autoscalingEnabled: true
      autoscalingMinCapacity: 1
      autoscalingMaxCapacity: 4
      clusterTags:
        tier: search
```

### Minimal (GCP Cloud SQL PostgreSQL)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Database
metadata:
  name: orders
  namespace: default
spec:
  name: example-orders
  provider: gcp
  engine: postgres
  engineVersion: "16"
  gcp:
    region: us-central1
```

### Full (GCP Cloud SQL PostgreSQL)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Database
metadata:
  name: billing
  namespace: default
spec:
  name: example-billing
  provider: gcp
  engine: postgres
  engineVersion: "16"
  storageGb: 50
  highAvailability: true
  databaseName: billing
  username: billing
  backupRetentionDays: 14
  maintenanceWindow: { day: sunday, startTime: "05:00" }
  deletionPolicy: Delete
  tags:
    team: payments
  networkRef:
    name: main              # a provider: gcp NetworkLookup: private IP on its network
  gcp:
    region: us-central1
    postgresql:
      tier: db-custom-2-7680
      edition: ENTERPRISE
      zone: us-central1-a
      ipConfiguration: { ipv4Enabled: false, sslMode: ENCRYPTED_ONLY }
      databaseFlags:
      - { name: log_min_duration_statement, value: "500" }
      insightsConfig: { queryStringLength: 2048 }
      additionalDatabases:
      - { name: reports, charset: UTF8, collation: en_US.UTF8 }
      additionalUsers:
      - { name: reporting }
      iamUsers:
      - { id: app, email: billing-app@my-project.iam.gserviceaccount.com }
      readReplicas:
      - { name: "0", zone: us-central1-b }
```

### GCP Cloud SQL MySQL

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Database
metadata:
  name: legacy
  namespace: default
spec:
  name: example-legacy
  provider: gcp
  engine: mysql
  engineVersion: "8.0"
  highAvailability: false
  gcp:
    region: us-central1
    mysql:
      tier: db-n1-standard-1
      additionalUsers:
      - { name: readonly, host: "10.%" }
```

### Baseline Guardrail

The platform team's suggested policy for every Database ([examples/guardrail-baseline.yaml](examples/guardrail-baseline.yaml)):

```yaml
# Suggested baseline for Database. A starting point for the platform team; not installed by the chart.
apiVersion: platform.zcentric.com/v1alpha1
kind: Guardrail
metadata:
  name: database-baseline
spec:
  target:
    kind: Database
  locked:
    # customer-managed keys for storage: uncomment with your keys (one region per Guardrail for AWS; scope it
    # with namespaceSelector), or use encryptionKeyRef: { name: platform-key } for a KeyLookup per namespace.
    # encryptionKey:
    #   aws: arn:aws:kms:us-east-1:111122223333:key/1234abcd-12ab-34cd-56ef-1234567890ab
    #   gcp: projects/my-project/locations/us-central1/keyRings/platform/cryptoKeys/databases
    aws:
      instance:
        storageEncrypted: true            # encrypted at rest (the AWS-managed key unless a customer key is set)
        publiclyAccessible: false         # no public endpoint
        autoMinorVersionUpgrade: true     # security patches land in the maintenance window
        copyTagsToSnapshot: true
      aurora:
        storageEncrypted: true
        copyTagsToSnapshot: true
    gcp:
      postgresql:
        ipConfiguration:
          sslMode: ENCRYPTED_ONLY         # TLS on every connection
      mysql:
        ipConfiguration:
          sslMode: ENCRYPTED_ONLY
  defaults:
    backupRetentionDays: 7                # daily automated backups kept a week
  forbidden: {}
  deletionPolicy:
    allowed: [Retain, Delete]             # Force would skip the final snapshot / backup
    default: Retain
  exceptions: []
```

With it, a database that sets nothing is encrypted at rest, has no public endpoint, takes minor upgrades in its
maintenance window, keeps 7 days of backups (a `backupRetentionDays` you set wins), and is `Retain`. On GCP every
connection must use TLS. These are rejected:

```yaml
spec:
  aws:
    instance:
      publiclyAccessible: true
# GuardrailViolation: spec.aws.instance.publiclyAccessible is locked to False by Guardrail database-baseline (got True)
---
spec:
  deletionPolicy: Force
# GuardrailViolation: spec.deletionPolicy 'Force' is not allowed by Guardrail database-baseline (allowed: Delete, Retain)
```

### In a Helm chart

```yaml
# templates/database.yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Database
metadata:
  name: {{ .Release.Name }}
spec:
  name: {{ .Release.Name }}-{{ .Release.Namespace }}
  provider: {{ .Values.database.provider | default "aws" }}
  engine: {{ .Values.database.engine | default "postgres" }}
  engineVersion: {{ .Values.database.engineVersion | quote }}
  username: app
  {{- with .Values.database.aws }}
  aws: {{- toYaml . | nindent 4 }}
  {{- end }}
  {{- with .Values.database.gcp }}
  gcp: {{- toYaml . | nindent 4 }}
  {{- end }}
---
# in the Deployment
envFrom:
- secretRef:
    name: database-{{ .Release.Name }}
```

## Connection Secret

`database-<metadata.name>` (or `spec.writeConnectionSecretToRef.name`), written once the host is known (and the
password, or its Secrets Manager ARN). Keys keep their last value if the provider briefly stops reporting them.

| Key | AWS | GCP |
|-----|-----|-----|
| `DATABASE_HOST`, `DATABASE_PORT` | instance address / cluster writer endpoint | private IP with a private network, else public IP |
| `DATABASE_NAME`, `DATABASE_USER`, `DATABASE_ENGINE` | yes | yes |
| `DATABASE_PASSWORD`, `DATABASE_URL` | unless `manageMasterUserPassword` | with the default user |
| `DATABASE_READER_HOST` | Aurora reader endpoint | first read replica |
| `DATABASE_PASSWORD_SECRET_ARN` | with `manageMasterUserPassword` | — |
| `DATABASE_REGION` | yes | — |
| `DATABASE_CONNECTION_NAME` | — | `project:region:instance`, for the Cloud SQL connectors |

`DATABASE_URL` is `postgresql://` or `mysql://user:password@host:port/database`, URL-encoded. Additional GCP users'
passwords are in the credentials Secret (`user-<name>`).

## Deletion

| `deletionPolicy` | While it exists | When the XR is deleted |
|------------------|-----------------|------------------------|
| `Retain` (default) | AWS `deletionProtection: true`; GCP `deletionProtection` + `deletionProtectionEnabled` | **left in the cloud** (database, groups, users) |
| `Delete` | protection off | deleted. AWS takes a final snapshot `final-<name>-<8 hex>` (instance: `finalSnapshotIdentifierPrefix`); GCP keeps a final backup 7 days (`finalBackupConfig`, unless you set it) |
| `Force` | protection off | deleted without a final snapshot / backup (`skipFinalSnapshot: true`) |

Setting `deletionProtection`, `skipFinalSnapshot` (or, with `Force`, `finalBackupConfig.enabled: true`) against
the policy is rejected, not overridden.

To delete a `Retain` database: set `deletionPolicy: Delete`, wait until the XR is `SYNCED=True` and the MRs show
protection off, then delete the XR. With Helm: `helm upgrade` with the new value, then `helm uninstall`.

The credentials Secret is not a cloud resource: it is deleted with the XR even under `Retain`. Copy it first if
the database outlives the XR, or reset the password afterwards.

## Engine upgrades (AWS)

Raising `engineVersion` (or `aws.<block>.engineVersion`) on AWS does not upgrade at once: the MRs stay on the
version the database runs until the maintenance window (`spec.maintenanceWindow`, or the one AWS assigned).
A new database is created on the version given; lowering the version is passed through as before.

| | RDS instance | Aurora |
|---|---|---|
| How | in place | `aws.aurora.upgrade.strategy`: `BlueGreen` (default) or `InPlace` |
| Before the window | `status.aws.upgrade.state: Waiting` | BlueGreen: the green copy on the new version is created at once (`Preparing`, then `Ready`) |
| In the window | the MRs get the new version with `applyImmediately` (`Upgrading`); kept after the window until AWS runs it | BlueGreen: switchover (`Upgrading`, about a minute of writes paused); InPlace: as RDS |
| After | `Done` | BlueGreen: the deployment record is deleted, the old cluster `<name>-old<n>` handled per `upgrade.oldCluster` |

- `applyImmediately: true` skips the wait (the provider upgrades on the next reconcile).
- A major version (16 → 17, 8.0 → 8.4) in place needs `allowMajorVersionUpgrade: true`; without it the upgrade
  doesn't start and `status.aws.upgrade.state` is `Failed`. Blue/green doesn't need it.
- Parameter / option groups have a fixed family, so a major upgrade creates new ones named `<name>-<family>`
  (`example-orders-postgres17`) next to the old ones; the old ones are deleted once nothing uses them. For Aurora,
  change `clusterParameterGroup.family` / `dbParameterGroup.family` together with the version: the new groups are
  the green copy's groups.
- Aurora blue/green needs logical replication on the source: a custom `clusterParameterGroup` with
  `rds.logical_replication: 1` (PostgreSQL) or `binlog_format` (MySQL), applied (rebooted) before the upgrade.
  Without it AWS refuses the deployment and the state is `Failed` with AWS's reason.

```yaml
spec:
  engineVersion: "17.4"           # was 16.4
  maintenanceWindow: { day: sunday, startTime: "05:00" }
  aws:
    aurora:
      clusterParameterGroup:
        family: aurora-postgresql17   # was aurora-postgresql16
        parameters:
        - { name: rds.logical_replication, value: "1", applyMethod: pending-reboot }
      upgrade:
        strategy: BlueGreen       # default; InPlace upgrades the cluster itself (downtime)
        oldCluster: Expire        # Delete | Keep | Expire (default)
        keepFor: 7d               # Expire only; default 7d
```

`upgrade.oldCluster` — after a switchover AWS keeps the old cluster (read-only, billed) as `<name>-old1`:

| Value | What happens |
|-------|--------------|
| `Delete` | deleted right after the switchover |
| `Expire` (default) | kept `keepFor` (default `7d`) as a fallback, then deleted |
| `Keep` | left running and no longer tracked: delete it yourself. Its parameter groups stay, observe-only |

The old cluster is deleted with a final snapshot (`final-<name>-old1-<date>`), without one under
`deletionPolicy: Force`.

## Status

| Field | Description |
|-------|-------------|
| `status.endpoint.address`, `.port` | Where apps connect (writer) |
| `status.readerEndpoint.address`, `.port` | Aurora reader endpoint / first GCP read replica |
| `status.message` | Human-readable state / error |
| `status.aws.dbInstance*` | RDS instance outputs: `dbInstanceAddress`, `dbInstanceArn`, `dbInstanceEndpoint`, `dbInstanceIdentifier`, `dbInstanceResourceId`, `dbInstanceStatus`, `dbInstanceMasterUserSecretArn`, … |
| `status.aws.cluster*` | Aurora outputs: `clusterArn`, `clusterEndpoint`, `clusterReaderEndpoint`, `clusterInstances.<key>`, `clusterMasterUserSecretArn`, `securityGroupId`, … |
| `status.gcp.*` | `instanceName`, `instanceConnectionName`, `instanceSelfLink`, `privateIpAddress`, `publicIpAddress`, `instanceServiceAccountEmailAddress`, `replicas.<name>` |
| `status.aws.upgrade` | Engine upgrade: `from`, `to`, `strategy`, `state` (`Waiting`, `Preparing`, `Ready`, `Upgrading`, `Done`, `Failed`), `since`, `window`, `message`, `blueGreenId`, `oldCluster` (`name`, `policy`, `state` `Retained`/`Deleting`/`Deleted`/`Kept`, `deleteAfter`) |
| `status.guardrails` | Guardrails applied and exceptions used |
