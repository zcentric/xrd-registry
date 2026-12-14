# Database

A relational database: an RDS instance or an Aurora cluster on AWS, a Cloud SQL instance on GCP, for
PostgreSQL, MySQL or (RDS only) MariaDB. App teams give a name, a cloud, an engine and a size; the
composition builds the database with its subnet/parameter/option groups, generates the master password into a
Secret, and writes a connection Secret apps load with `envFrom`.

The settings that mean the same on every cloud sit at the root of the spec (`engine`, `engineVersion`,
`storageGb`, `highAvailability`, `databaseName`, `username`, `port`, `backupRetentionDays`,
`maintenanceWindow`, `networkRef`, `encryptionKey`). Each cloud has one block per reference module, chosen by
the root fields: `aws.instance` or `aws.aurora` (`spec.aurora`), `gcp.postgresql` or `gcp.mysql`
(`spec.engine`). A block holds every input of its module, and a field set there wins over the root field.

## Minimal example

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Database
metadata: { name: orders, namespace: my-team }
spec:
  name: my-team-orders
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

Apps read `DATABASE_URL` (or `DATABASE_HOST`, `DATABASE_PASSWORD`, …) from the Secret `database-orders`
(see USAGE.md).

## What gets created

| Cloud | Resources |
|-------|-----------|
| all | `Secret` `database-<metadata.name>-credentials` with the generated passwords (first reconcile), the connection Secret `database-<metadata.name>` |
| aws, `instance` | `Instance`; `ParameterGroup` (when a family is known), `OptionGroup` (MySQL/MariaDB), `SubnetGroup` (`createDbSubnetGroup` or `networkRef`), log `Group`s (`createCloudwatchLogGroup`), `InstanceRoleAssociation`s, `SecretRotation` (with `manageMasterUserPassword` rotation) |
| aws, `aurora` | `Cluster`, a `ClusterInstance` per `instances` entry, `SecurityGroup` + rules (`createSecurityGroup`, default on), `SubnetGroup`, `ClusterParameterGroup` / `ParameterGroup`, `ClusterEndpoint`s, `ClusterRoleAssociation`s, `ClusterActivityStream`, log `Group`s, Application Auto Scaling `Target` + `Policy` (`autoscalingEnabled`), `SecretRotation` |
| gcp | `DatabaseInstance`, `Database`s, `User`s (default, additional, IAM), replica `DatabaseInstance`s (`readReplicas`), `ProjectIAMMember`s for `databaseIntegrationRoles` |

Modelled on `terraform-aws-modules/rds/aws@7.2.2`, `terraform-aws-modules/rds-aurora/aws@10.4.2` and
`terraform-google-modules/sql-db/google@28.4.0` (`postgresql`, `mysql` submodules); see
[reference.yaml](reference.yaml). AWS uses `provider-aws-rds`, `-ec2`, `-cloudwatchlogs`, `-appautoscaling` and
`-secretsmanager`; GCP uses `provider-gcp-sql` and `provider-gcp-cloudplatform`. Not modelled: IAM role creation
(pass `monitoringRoleArn` and role ARNs), password inputs (the registry generates passwords), GCP Autokey, and
Terraform-only inputs.

Deliberate difference from the AWS modules: `manageMasterUserPassword` defaults to **false**, so the password
reaches the app's Secret. Set it true for an RDS-managed Secrets Manager secret instead.

On AWS a raised `engineVersion` waits for the maintenance window: RDS instances upgrade in place, Aurora through
a blue/green deployment by default (`aws.aurora.upgrade`), with the old cluster deleted at once, after a set time,
or kept. USAGE.md "Engine upgrades".

## Guardrails

The platform team decides policy by deploying `Guardrail` resources (see the root README). A suggested baseline
is in [examples/guardrail-baseline.yaml](examples/guardrail-baseline.yaml), not installed by default. In plain
words it: keeps RDS and Aurora storage encrypted, RDS instances off the public internet, minor engine upgrades
on, and tags copied to snapshots; requires TLS for every Cloud SQL connection; keeps 7 days of automated backups
unless the team sets its own retention; and allows only `Retain` or `Delete`. A customer-managed key can be
locked in it (commented out). USAGE.md quotes it with examples.

## Dependencies

Optional: a [NetworkLookup](../networklookup/README.md) via `spec.networkRef` for the subnet group (AWS), the
Aurora security group's VPC, or the private network (GCP), required for Aurora unless `vpcId` is given; a
[KeyLookup](../keylookup/README.md) via `spec.encryptionKeyRef` for a customer-managed key.

See [USAGE.md](USAGE.md), [IAM.md](IAM.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
