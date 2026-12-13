# Registry

A container image repository: Amazon ECR on AWS, an Artifact Registry repository on GCP. App teams
give a name and a cloud; the composition builds the repository and its access policy, and writes a
Secret with the URL to push to and pull from.

The settings that mean the same on both clouds sit at the root of the spec (`immutableTags`,
`encryptionKey`, `encryptionKeyRef`); the cloud block (`aws:`, `gcp:`) holds every repository input
of the reference module, and a field set there wins over the root field it maps from.

## Minimal example

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Registry
metadata: { name: images, namespace: my-team }
spec:
  name: my-team-images
  provider: aws
  aws:
    region: us-east-1
```

CI pushes to `REGISTRY_URL` from the Secret `registry-images` (see USAGE.md).

## What gets created

| Cloud | Resources |
|-------|-----------|
| aws | `Repository` (ECR, `ecr.aws.m.upbound.io`), `RepositoryPolicy` (module default policy; `aws.attachRepositoryPolicy`), `LifecyclePolicy` when `aws.repositoryLifecyclePolicy` is set. With `aws.repositoryType: public`: an ECR Public `Repository` + `RepositoryPolicy` (`ecrpublic.aws.m.upbound.io`, us-east-1 only) |
| gcp | `RegistryRepository` (`artifact.gcp.m.upbound.io`; format `DOCKER` unless `gcp.format` says otherwise), a `RegistryRepositoryIAMMember` per `gcp.members.readers` / `writers` entry |

Modelled on `terraform-aws-modules/ecr/aws@3.2.1` and `GoogleCloudPlatform/artifact-registry/google@0.9.0`
(see [reference.yaml](reference.yaml)). AWS uses `provider-aws-ecr` (and `provider-aws-ecrpublic` for
public repositories); GCP uses `provider-gcp-artifact`. Not modelled: the ECR module's registry-wide
settings (registry policy, replication, registry scanning configuration, pull-through cache rules): there
is one of each per account and region, so per-repository XRs would overwrite each other. The GCP module's
VPC-SC config is not modelled either (no MR in provider-gcp v3.2.0).

## Guardrails

The platform team decides policy by deploying `Guardrail` resources (see the root README). A
suggested baseline is in [examples/guardrail-baseline.yaml](examples/guardrail-baseline.yaml), not
installed by default. In plain words it: scans every image pushed to ECR, makes image tags immutable
unless the team opts out (on both clouds), forbids ECR Public repositories (readable by anyone), and
allows only `Retain` or `Delete`. A customer-managed key can be locked in it (commented out). USAGE.md
quotes it with examples.

## Dependencies

None. Optional: a [KeyLookup](../keylookup/README.md) via `spec.encryptionKeyRef` for a
customer-managed key.

See [USAGE.md](USAGE.md), [IAM.md](IAM.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
