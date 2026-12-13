# Registry — Usage

## Shared fields

| Field | Required | Default | Description |
|-------|----------|---------|-------------|
| `spec.name` | yes | | Names the repository (ECR repository name / Artifact Registry repository id). Lowercase, digits and `-`, 3–63 characters; on GCP it must start with a letter. Immutable. |
| `spec.provider` | yes | | `aws` or `gcp`. Immutable. Needs the matching `spec.aws` (with `region`) / `spec.gcp` (with `location`) block. |
| `spec.immutableTags` | no | cloud default (AWS `IMMUTABLE`, GCP mutable) | A pushed tag can't be overwritten. AWS → `aws.repositoryImageTagMutability` `IMMUTABLE` / `MUTABLE`; GCP → `gcp.dockerConfig.immutableTags` (DOCKER repositories only; another `gcp.format` is rejected). A cloud field you set wins, e.g. `IMMUTABLE_WITH_EXCLUSION` with exclusion filters. |
| `spec.encryptionKeyRef.name` | no | — | A [KeyLookup](../keylookup/USAGE.md) in this namespace: its key fills `encryptionKey.<cloud>` (if both are set they must be the same key). Waits, keeping what exists, while the lookup isn't ready. |
| `spec.encryptionKey.aws` / `.gcp` | no | — | Customer-managed key for images at rest; the repository uses its own cloud's entry. AWS: key or alias ARN in `aws.region` → `aws.repositoryEncryptionType: KMS` + `aws.repositoryKmsKey`. GCP: `projects/…/locations/<gcp.location>/keyRings/…/cryptoKeys/…` → `gcp.kmsKeyName`. Set it at creation: neither cloud re-keys a repository (changing it replaces the repository). Usually locked by the platform's Guardrail. |
| `spec.tags` | no | `{}` | AWS tags / GCP labels. The platform sets `managed-by`, `xr-namespace` and `xr-name`; setting them yourself is rejected. |
| `spec.deletionPolicy` | no | Guardrail default, else `Retain` | See [Deletion](#deletion). |
| `spec.writeConnectionSecretToRef.name` | no | `registry-<metadata.name>` | Name of the Secret apps read. See [Connection Secret](#connection-secret). |

## `spec.aws`

Every repository input of `terraform-aws-modules/ecr/aws@3.2.1`, camelCased, with the module's types and
nesting. Module defaults apply when a field is unset; a Guardrail `defaults` or `locked` value takes precedence
over them. These rules follow the module:

- `repositoryType` (default `private`, immutable): `public` builds an ECR Public repository instead (us-east-1
  only; anyone can pull; no tag mutability, scanning or encryption settings; `publicRepositoryCatalogData` applies).
- `createRepositoryPolicy` (default `true`) writes the module's policy once the repository exists: `PrivateReadOnly`
  for `repositoryReadAccessArns` + `repositoryReadWriteAccessArns` (none given: the repository's own account),
  `PrivateLambdaReadOnly` for `repositoryLambdaReadAccessArns`, `ReadWrite` (push) for `repositoryReadWriteAccessArns`,
  then `repositoryPolicyStatements` (a later statement replaces an earlier one with the same `Sid`). Public
  repositories get `PublicReadOnly` (default principal `*`). With `createRepositoryPolicy: false`, `repositoryPolicy`
  (a JSON document) is attached instead. `attachRepositoryPolicy: false` attaches none (private only).
- `repositoryLifecyclePolicy` (a JSON lifecycle document) becomes a `LifecyclePolicy` when `createLifecyclePolicy`
  is true (the default). Unlike the module, an empty policy creates nothing (AWS rejects an empty one).
- `repositoryKmsKey` needs `repositoryEncryptionType: KMS`; `KMS` without a key uses the AWS-managed `aws/ecr` key.
  The encryption settings can't change after creation.


| Field | Type | Module default | Module variable | Description |
|-------|------|----------------|-----------------|-------------|
| `attachRepositoryPolicy` | boolean | `true` | `attach_repository_policy` | Determines whether a repository policy will be attached to the repository |
| `createLifecyclePolicy` | boolean | `true` | `create_lifecycle_policy` | Determines whether a lifecycle policy will be created |
| `createRepositoryPolicy` | boolean | `true` | `create_repository_policy` | Determines whether a repository policy will be created |
| `publicRepositoryCatalogData` | object | — | `public_repository_catalog_data` | Catalog data configuration for the repository |
| `region` | string | — | `region` | Region where this resource will be managed. Defaults to the Region set in the provider configuration. |
| `repositoryEncryptionType` | string | — | `repository_encryption_type` | The encryption type for the repository. Must be one of: `KMS` or `AES256`. Defaults to `AES256` |
| `repositoryImageScanOnPush` | boolean | `true` | `repository_image_scan_on_push` | Indicates whether images are scanned after being pushed to the repository (`true`) or not scanned (`false`) |
| `repositoryImageTagMutability` | string | `"IMMUTABLE"` | `repository_image_tag_mutability` | The tag mutability setting for the repository. Must be one of: `MUTABLE`, `MUTABLE_WITH_EXCLUSION`, `IMMUTABLE`, or `IMMUTABLE_WITH_EXCLUSION`. Defaults to `IMMUTABLE` |
| `repositoryImageTagMutabilityExclusionFilter` | array | — | `repository_image_tag_mutability_exclusion_filter` | Configuration block that defines filters to specify which image tags can override the default tag mutability setting. Only applicable when image_tag_mutability is set to IMMUTABLE_WITH_EXCLUSION or MUTABLE_WITH_EXCLUSION. |
| `repositoryKmsKey` | string | — | `repository_kms_key` | The ARN of the KMS key to use when encryption_type is `KMS`. If not specified, uses the default AWS managed key for ECR |
| `repositoryLambdaReadAccessArns` | array | — | `repository_lambda_read_access_arns` | The ARNs of the Lambda service roles that have read access to the repository |
| `repositoryLifecyclePolicy` | string | — | `repository_lifecycle_policy` | The policy document. This is a JSON formatted string. See more details about [Policy Parameters](http://docs.aws.amazon.com/AmazonECR/latest/userguide/LifecyclePolicies.html#lifecycle_policy_parameters) in the official AWS docs |
| `repositoryPolicy` | string | — | `repository_policy` | The JSON policy to apply to the repository. If not specified, uses the default policy |
| `repositoryPolicyStatements` | map | — | `repository_policy_statements` | A map of IAM policy [statements](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/data-sources/iam_policy_document#statement) for custom permission usage |
| `repositoryReadAccessArns` | array | — | `repository_read_access_arns` | The ARNs of the IAM users/roles that have read access to the repository |
| `repositoryReadWriteAccessArns` | array | — | `repository_read_write_access_arns` | The ARNs of the IAM users/roles that have read/write access to the repository |
| `repositoryType` | string | `"private"` | `repository_type` | The type of repository to create. Either `public` or `private` |

Not available: `create_registry_policy`: registry-wide: one registry policy per account and region, not per repository; `create_registry_replication_configuration`: registry-wide: one replication configuration per account and region, not per repository; `create_repository`: XR existence controls creation; `create`: XR existence controls creation; `manage_registry_scanning_configuration`: registry-wide: one scanning configuration per account and region, not per repository; `registry_policy`: registry-wide: one registry policy per account and region, not per repository; `registry_pull_through_cache_rules`: registry-wide: a rule creates other repositories on demand (not owned by this XR, untaggable); `registry_replication_rules`: registry-wide: one replication configuration per account and region, not per repository; `registry_scan_rules`: registry-wide: one scanning configuration per account and region, not per repository; `registry_scan_type`: registry-wide: one scanning configuration per account and region, not per repository; `repository_force_delete`: shared field: spec.deletionPolicy Force sets forceDelete; `repository_name`: spec.name names the repository; `tags`: spec.tags (org tags added by the platform).

## `spec.gcp`

Every repository input of `GoogleCloudPlatform/artifact-registry/google@0.9.0`, camelCased. `location` is required.

- `format` has no module default; here it defaults to `DOCKER` (a Registry is a container registry). `format`,
  `mode` and `location` are immutable (GCP replaces the repository).
- `members.readers` / `members.writers`: IAM members (`user:…`, `serviceAccount:…`, `group:…`) granted
  `roles/artifactregistry.reader` / `roles/artifactregistry.writer` on this repository once it exists.
- `cleanupPolicies`: a map of policy id → `{action: DELETE|KEEP, condition: {…}, mostRecentVersions: {…}}`.
  `cleanupPolicyDryRun: true` only reports what would be deleted.
- `remoteRepositoryConfig.disableUpstreamValidation` defaults to `true` (module behaviour).
  `upstreamCredentials.passwordSecretVersion` names a Secret Manager secret version, never the password.


| Field | Type | Module default | Module variable | Description |
|-------|------|----------------|-----------------|-------------|
| `cleanupPolicies` | map | — | `cleanup_policies` | Cleanup policies for this repository. Cleanup policies indicate when certain package versions can be automatically deleted. Map keys are policy IDs supplied by users during policy creation. They must unique within a repository and be under 128 characters in length. |
| `cleanupPolicyDryRun` | boolean | `false` | `cleanup_policy_dry_run` | If true, the cleanup pipeline is prevented from deleting versions in this repository |
| `description` | string | — | `description` | The user-provided description of the repository |
| `dockerConfig` | object | — | `docker_config` | Docker repository config contains repository level configuration for the repositories of docker type |
| `format` | string | — (here `"DOCKER"`) | `format` | The format of packages that are stored in the repository. You can only create alpha formats if you are a member of the alpha user group. |
| `kmsKeyName` | string | — | `kms_key_name` | The Cloud KMS resource name of the customer managed encryption key that’s used to encrypt the contents of the Repository. Has the form: projects/my-project/locations/my-region/keyRings/my-kr/cryptoKeys/my-key. This value may not be changed after the Repository has been created |
| `location` | string | — | `location` | The name of the location this repository is located in |
| `mavenConfig` | object | — | `maven_config` | MavenRepositoryConfig is maven related repository details. Provides additional configuration details for repositories of the maven format type. |
| `members` | map | — | `members` | Artifact Registry Reader and Writer roles for Users/SAs. Key names must be readers and/or writers |
| `mode` | string | `"STANDARD_REPOSITORY"` | `mode` | The mode configures the repository to serve artifacts from different sources. Default value is STANDARD_REPOSITORY. Possible values are: STANDARD_REPOSITORY, VIRTUAL_REPOSITORY, REMOTE_REPOSITORY |
| `remoteRepositoryConfig` | object | — | `remote_repository_config` | Configuration specific for a Remote Repository. |
| `virtualRepositoryConfig` | object | — | `virtual_repository_config` | Configuration specific for a Virtual Repository. |

Not available: `enable_vpcsc_policy`: provider-gcp-artifact v3.2.0 has no VPCSCConfig MR (and it is per project and location, not per repository); `labels`: spec.tags (org labels added by the platform); `project_id`: the provider's project (setting gcpProject), like the AWS account; `repository_id`: spec.name names the repository; `vpcsc_policy`: provider-gcp-artifact v3.2.0 has no VPCSCConfig MR (and it is per project and location, not per repository).

## Examples

### Minimal (AWS)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Registry
metadata:
  name: images
  namespace: default
spec:
  name: example-images
  provider: aws
  aws:
    region: us-east-1
```

A private ECR repository with immutable tags, scan on push, AES256 encryption, and a policy that lets the
account pull.

### Full (AWS)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Registry
metadata:
  name: api
  namespace: default
spec:
  name: example-api
  provider: aws
  tags: { team: a }
  deletionPolicy: Delete
  immutableTags: true                   # aws.repositoryImageTagMutability IMMUTABLE
  writeConnectionSecretToRef: { name: api-registry }
  aws:
    region: us-east-1
    repositoryEncryptionType: KMS        # AWS-managed aws/ecr key (spec.encryptionKey.aws for a customer key)
    repositoryImageScanOnPush: true
    repositoryReadAccessArns:
    - arn:aws:iam::111122223333:role/eks-nodes
    repositoryReadWriteAccessArns:
    - arn:aws:iam::111122223333:role/ci-publisher
    repositoryPolicyStatements:
      crossAccountPull:
        sid: CrossAccountPull
        actions: [ecr:BatchGetImage, ecr:GetDownloadUrlForLayer]
        principals:
        - { type: AWS, identifiers: ['arn:aws:iam::444455556666:root'] }
    repositoryLifecyclePolicy: |
      {"rules": [{"rulePriority": 1, "description": "Keep last 30 images",
                  "selection": {"tagStatus": "tagged", "tagPrefixList": ["v"], "countType": "imageCountMoreThan", "countNumber": 30},
                  "action": {"type": "expire"}}]}
```

### Minimal (GCP)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Registry
metadata:
  name: images
  namespace: default
spec:
  name: example-images
  provider: gcp
  gcp:
    location: us-central1
```

The project is the provider's (chart value `gcp.project`).

### Full (GCP)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Registry
metadata:
  name: api
  namespace: default
spec:
  name: example-api
  provider: gcp
  tags: { team: a }
  deletionPolicy: Delete
  immutableTags: true                   # gcp.dockerConfig.immutableTags
  gcp:
    location: us-central1
    format: DOCKER
    description: API service images
    members:
      readers: ['serviceAccount:gke-nodes@my-project.iam.gserviceaccount.com']
      writers: ['serviceAccount:ci-publisher@my-project.iam.gserviceaccount.com']
    cleanupPolicies:
      keep-recent:
        action: KEEP
        mostRecentVersions: { keepCount: 30 }
      delete-untagged:
        action: DELETE
        condition: { tagState: UNTAGGED, olderThan: 604800s }
```

### Baseline Guardrail

The suggested baseline for the platform team (not installed by the chart):

```yaml
# Suggested baseline for Registry. A starting point for the platform team; not installed by the chart.
apiVersion: platform.zcentric.com/v1alpha1
kind: Guardrail
metadata:
  name: registry-baseline
spec:
  target:
    kind: Registry
  locked:
    # customer-managed keys for images at rest: uncomment with your keys (one region per Guardrail; scope it with
    # namespaceSelector). Each repository uses its own cloud's entry. Set at creation: neither cloud re-keys a repository.
    # encryptionKey:
    #   aws: arn:aws:kms:us-east-1:111122223333:key/1234abcd-12ab-34cd-56ef-1234567890ab
    #   gcp: projects/my-project/locations/us-central1/keyRings/platform/cryptoKeys/registries
    # Or, for every region at once: each repository uses its namespace's KeyLookup named platform-key.
    # encryptionKeyRef: { name: platform-key }
    aws:
      # every pushed image is scanned for known vulnerabilities
      repositoryImageScanOnPush: true
  defaults:
    # a pushed tag always names the same image (deploys by tag can't be swapped underneath); teams that need a
    # moving tag set immutableTags: false or an *_WITH_EXCLUSION mutability on AWS
    immutableTags: true
  forbidden:
    # ECR Public repositories are readable by anyone on the internet
    aws.repositoryType: [public]
  deletionPolicy:
    allowed: [Retain, Delete]
    default: Retain
  exceptions: []
```

With it, a repository that sets nothing gets immutable tags on both clouds, scan on push on ECR, and `Retain`.
These are rejected:

```yaml
spec:
  aws:
    region: us-east-1
    repositoryImageScanOnPush: false
# GuardrailViolation: spec.aws.repositoryImageScanOnPush is locked to True by Guardrail registry-baseline (got False)
---
spec:
  aws:
    region: us-east-1
    repositoryType: public
# GuardrailViolation: spec.aws.repositoryType value 'public' is forbidden by Guardrail registry-baseline
---
spec:
  deletionPolicy: Force
# GuardrailViolation: spec.deletionPolicy 'Force' is not allowed by Guardrail registry-baseline (allowed: Delete, Retain)
```

A team that needs a moving tag (`latest`) sets `immutableTags: false` (a default, not a lock), or on AWS
`aws.repositoryImageTagMutability: IMMUTABLE_WITH_EXCLUSION` with `aws.repositoryImageTagMutabilityExclusionFilter`.

### In a Helm chart

```yaml
# templates/registry.yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Registry
metadata:
  name: {{ .Release.Name }}
spec:
  name: {{ .Release.Name }}-{{ .Release.Namespace }}
  provider: {{ .Values.registry.provider | default "aws" }}
  {{- with .Values.registry.aws }}
  aws: {{- toYaml . | nindent 4 }}
  {{- end }}
  {{- with .Values.registry.gcp }}
  gcp: {{- toYaml . | nindent 4 }}
  {{- end }}
```

## Connection Secret

`registry-<metadata.name>` (or `spec.writeConnectionSecretToRef.name`), written once the repository exists. No
credentials: CI and nodes log in with their own role / service account (`aws ecr get-login-password`,
`gcloud auth configure-docker <REGISTRY_HOST>`).

| Key | AWS | GCP |
|-----|-----|-----|
| `REGISTRY_URL` | `<account>.dkr.ecr.<region>.amazonaws.com/<name>` (public: `public.ecr.aws/<alias>/<name>`) | `<location>-docker.pkg.dev/<project>/<name>` |
| `REGISTRY_HOST` | `<account>.dkr.ecr.<region>.amazonaws.com` (public: `public.ecr.aws`) | `<location>-docker.pkg.dev` |
| `REGISTRY_NAME` | repository name | repository id |
| `REGISTRY_REGION` | `aws.region` | `gcp.location` |
| `REGISTRY_PROJECT` | — | project |

An image is `$REGISTRY_URL/<image>:<tag>` on GCP and `$REGISTRY_URL:<tag>` on ECR (an ECR repository holds one image name).

## Deletion

| `deletionPolicy` | While it exists | When the XR is deleted |
|------------------|-----------------|------------------------|
| `Delete` | — (neither cloud has deletion protection for repositories) | AWS: deleted only if empty (ECR refuses while images remain; the MR keeps retrying). GCP: deleted **with its images** |
| `Retain` (default) | — | **left in the cloud** (repository, policies, IAM members) |
| `Force` | — | deleted with its images (AWS `forceDelete` / ECR Public `forceDestroy`) |

To delete a `Retain` repository: set `deletionPolicy: Delete` (or `Force`), wait until the XR is `SYNCED=True`, then
delete the XR. With Helm: `helm upgrade` with the new value, then `helm uninstall`. The suggested baseline forbids `Force`.

## Status

| Field | Description |
|-------|-------------|
| `status.message` | Human-readable state / error |
| `status.aws.repositoryName`, `repositoryArn`, `repositoryRegistryId`, `repositoryUrl` | The repository (module outputs) |
| `status.gcp.artifactId`, `artifactName`, `createTime`, `updateTime` | The repository (module outputs) |
| `status.guardrails` | Guardrails applied and exceptions used |
