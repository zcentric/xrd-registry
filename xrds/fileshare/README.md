# FileShare

A shared network file system that many pods mount at once (`ReadWriteMany`): Amazon EFS on AWS, Filestore on GCP.
App teams give a name, a cloud and a `networkRef`; the composition builds the file system where their pods can reach
it, with the security baseline the platform locks, and writes a connection Secret with what a PersistentVolume or an
NFS mount needs.

Shared fields sit at the root of the spec (`networkRef`, `encryptionKey` / `encryptionKeyRef`, `tags`,
`deletionPolicy`). Each cloud block holds every input of its reference; a cloud field you set wins over the root
field. Capacity and throughput stay per cloud: EFS grows by itself, Filestore has a fixed size per tier.

## Minimal example

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: FileShare
metadata: { name: shared, namespace: my-team }
spec:
  name: my-team-shared
  provider: aws
  networkRef: { name: main }          # a NetworkLookup in this namespace
  aws:
    region: us-east-1
    securityGroupIngressRules:
      vpc: { cidrIpv4: 10.0.0.0/16 }  # NFS from the VPC; nothing is open by default
```

Pods mount it through the EFS / Filestore CSI driver with the values in the Secret `fileshare-shared`
(see USAGE.md "Mounting it in pods").

## What gets created

| Cloud | Resources |
|-------|-----------|
| all | the connection Secret `fileshare-<metadata.name>` |
| aws | `FileSystem`; a `MountTarget` per subnet of the `networkRef` tier (or per `mountTargets` entry); `SecurityGroup` + `SecurityGroupIngressRule` / `SecurityGroupEgressRule`s (with mount targets, `createSecurityGroup` default on); `FileSystemPolicy` (default on: TLS required); `AccessPoint`s; `BackupPolicy` (default on, enabled); `ReplicationConfiguration` (`createReplicationConfiguration`) |
| gcp | one Filestore `Instance` (one file share, one network) |

Modelled on `terraform-aws-modules/efs/aws@2.2.1` and, for GCP, the `google_filestore_instance` resource itself
(no Filestore module is published on the Terraform registry; defaults and outputs follow
`GoogleCloudPlatform/terraform-google-cloud-filestore@0.3.0` on GitHub); see [reference.yaml](reference.yaml).
AWS uses `provider-aws-efs` and `provider-aws-ec2`; GCP uses `provider-gcp-filestore`. Not modelled: Filestore
backups and snapshots (separate resources), the EFS CSI driver and its IAM (a cluster add-on).

## Guardrails

The platform team decides policy by deploying `Guardrail` resources (see the root README). A suggested baseline
is in [examples/guardrail-baseline.yaml](examples/guardrail-baseline.yaml), not installed by default. In plain
words it: keeps EFS encrypted at rest, always attaches the file system policy that refuses clients without TLS
(and can't be bypassed with the lockout check), gives mount targets the XR's own security group, turns AWS Backup
on unless the team opts out, and allows `Retain` or `Delete` only (default `Retain`). Filestore is always encrypted
and private, so it locks nothing on GCP. Uncomment `encryptionKey` to require customer-managed keys.

## Dependencies

`spec.networkRef` names a [NetworkLookup](../networklookup/README.md) in the same namespace (optional, but without
it on AWS there are no mount targets unless you list `aws.mountTargets`). While the lookup is missing or not ready
the XR waits (`Waiting for NetworkLookup <name>: …`) and keeps what exists. `spec.encryptionKeyRef` likewise names
a [KeyLookup](../keylookup/README.md).

See [USAGE.md](USAGE.md), [IAM.md](IAM.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
