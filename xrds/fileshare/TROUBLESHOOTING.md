# FileShare — Troubleshooting

Commands assume the local cluster; on a real cluster use its context explicitly.

```bash
K="kubectl --context orbstack"
$K get fileshares -n <ns>
$K describe fileshare <xr> -n <ns>        # status.message, conditions, events
$K get managed -n <ns>                    # composed resources
$K describe filesystem.efs.aws.m.upbound.io <mr> -n <ns>   # provider error (MountTarget, AccessPoint, Instance, …)
```

## Common states

| Message / condition | Cause | Fix |
|---------------------|-------|-----|
| `spec.aws is required when provider is aws` | missing cloud block | add `spec.aws` (with `region`) / `spec.gcp` (with `location`) |
| `Waiting for NetworkLookup main: not found` / `…: <message>` | the `networkRef` lookup is missing or not Ready | create it / read its `status.message`; the XR keeps what exists meanwhile |
| `InvalidSpec: spec.networkRef: NetworkLookup main has no private subnets` | the VPC has no subnets of that tier | pick `networkRef.subnets`, or list `aws.mountTargets` |
| `InvalidSpec: spec.networkRef: NetworkLookup main has no GCP network` | the lookup is `provider: aws` | point at a `provider: gcp` lookup |
| `InvalidSpec: spec.aws.kmsKeyArn needs aws.encrypted: true` | a key on an unencrypted file system | drop `encrypted: false` |
| `InvalidSpec: spec.aws.throughputMode provisioned needs aws.provisionedThroughputInMibps` | | set the throughput |
| `InvalidSpec: spec.aws.createReplicationConfiguration needs aws.replicationConfigurationDestination` | | set the destination `region` or `availabilityZoneName` |
| `InvalidSpec: spec.aws.availabilityZoneName (One Zone): set aws.mountTargets …` | One Zone file system with `networkRef` | list the mount target in that zone |
| `InvalidSpec: spec.encryptionKey.<cloud>: the key is in …` | key in another region | use a key in the file system's region |
| `InvalidSpec: spec.gcp.deletionProtectionEnabled … contradicts deletionPolicy …` | both set, disagreeing | leave `deletionProtectionEnabled` unset; `deletionPolicy` decides |
| `GuardrailViolation: …` | a field is locked to another value, a value is forbidden, or the deletionPolicy isn't allowed | change the XR, or ask the platform team for an exception in the named Guardrail |
| `GuardrailConflict` / `GuardrailInvalid` | two Guardrails disagree / a Guardrail is broken | platform team: `kubectl get guardrails`, read status |
| MountTarget `MountTargetConflict` | two mount targets in one AZ (a tier with several subnets per AZ) | list `aws.mountTargets`, one subnet per AZ |
| MountTarget `Synced=False`, `UnsupportedAvailabilityZone` / subnet errors | EFS isn't offered in that AZ, or the subnet is in another VPC than the security group | pick other subnets / fix `securityGroupVpcId` |
| FileSystemPolicy `PolicyNotFound` / `InvalidPolicyException` / lockout error | a policy statement locks the provider out | fix `policyStatements`; `bypassPolicyLockoutSafetyCheck` only if you mean it |
| Pods: `mount.nfs: access denied by server` | TLS required (`denyNonsecureTransport`) but mounted without `tls`, or no ingress rule for NFS (2049) | mount with the EFS CSI driver / `-o tls`; add `securityGroupIngressRules` |
| Filestore `Instance` `Synced=False` with a capacity error | `capacityGb` outside the tier's range or step | see the `capacityGb` row in USAGE.md |

The connection Secret appears once the file system / instance exists (`FILESHARE_ID` + DNS name on AWS,
`FILESHARE_IP` on GCP); a pod that `envFrom`s it waits until then.

## Deletion didn't delete

`deletionPolicy: Retain` (the default) leaves the file system in the cloud. See USAGE.md "Deletion". On GCP,
`Retain` also turns on deletion protection, so a manual delete in the console fails until it's turned off.

## aws-emulator gaps

Not run yet. aws-emulator implements every service with a published API model, and its evaluation suite has
EFS fidelity tests for every API the provider calls (file systems, mount targets, access points, backup / file
system policies, replication, tags); how many pass is not checked here. It does not evaluate IAM or file system
policies, and nothing can mount NFS from it: e2e asserts the configuration (encrypted, policy present, tags), not
access.
