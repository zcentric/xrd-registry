# Registry — IAM

## AWS

Crossplane acts in the AWS account it runs in via `ClusterProviderConfig/default`
(IRSA / EKS Pod Identity on the provider pods).

## Provider policy: [iam/provider-policy.json](iam/provider-policy.json)

Changes and deletes only repositories tagged `managed-by=crossplane` (AGENTS.md "Provider IAM"). ECR
and ECR Public evaluate `aws:RequestTag` on `CreateRepository`/`TagResource` and `aws:ResourceTag` on
repository actions; the repository policy and lifecycle policy are actions on the tagged repository, so
every statement that changes AWS is scoped.

| Statement | Allows | Scoped by |
|-----------|--------|-----------|
| `Read` | `ecr:DescribeRepositories`, `GetLifecyclePolicy`, `GetRepositoryPolicy`, `ListTagsForResource`; `ecr-public:DescribeRepositories`, `GetRepositoryCatalogData`, `GetRepositoryPolicy`, `ListTagsForResource` | — (reads only) |
| `RepositoryCreateOnlyTagged` | `ecr:CreateRepository`, `ecr:TagResource` | request carries `managed-by=crossplane` |
| `RepositoryManageOnlyTagged` | `ecr:PutImageTagMutability`, `PutImageScanningConfiguration`, `SetRepositoryPolicy`, `DeleteRepositoryPolicy`, `PutLifecyclePolicy`, `DeleteLifecyclePolicy`, `DeleteRepository`, `TagResource`, `UntagResource` | repository's `managed-by=crossplane` tag |
| `PublicRepositoryCreateOnlyTagged` | `ecr-public:CreateRepository`, `ecr-public:TagResource` | request carries `managed-by=crossplane` |
| `PublicRepositoryManageOnlyTagged` | `ecr-public:PutRepositoryCatalogData`, `SetRepositoryPolicy`, `DeleteRepositoryPolicy`, `DeleteRepository`, `TagResource`, `UntagResource` | repository's `managed-by=crossplane` tag |
| `KeepManagedByTag` (Deny) | removing the `managed-by` tag | — |
| `NoOtherManagedByValue` (Deny) | creating or tagging with `managed-by` other than `crossplane` | — |
| `NoClaimingOthers` (Deny) | tagging a repository whose `managed-by` is another value | — |

If no team may create public repositories, drop the two `PublicRepository*` statements (the suggested
baseline Guardrail already forbids `aws.repositoryType: public`).

### Limits

- A repository with **no** `managed-by` tag can be claimed: `TagResource` with `managed-by=crossplane`
  passes `RepositoryCreateOnlyTagged`. An SCP that denies `ecr:TagResource` with `aws:RequestTag/managed-by`
  to every principal but Crossplane's closes that.
- `DeleteRepository` with `force` (deletionPolicy `Force`) deletes the images too; it needs no extra action.
- Customer-managed keys: ECR uses the key through a grant it creates when the repository is created. The
  provider's role then needs `kms:CreateGrant`, `kms:DescribeKey` and `kms:RetireGrant` on the key. They are
  not in this policy (they can't be scoped by the repository's tag); grant them in the **key policy**, limited
  with `kms:ViaService: ecr.<region>.amazonaws.com`. `KMS` without a key (the `aws/ecr` managed key) needs nothing.
- Registry-wide settings (scanning configuration, replication, registry policy, pull-through cache) are not
  composed, so the provider needs none of their permissions.

## GCP

Crossplane works in the GCP project of `ClusterProviderConfig/default`. Give its service account, in
that project:

| Role | For |
|------|-----|
| `roles/artifactregistry.admin` | repositories and their IAM members (`gcp.members`) |
| `roles/cloudkms.cryptoKeyEncrypterDecrypter` on the key | not the provider's: grant it to the Artifact Registry service agent (`service-<number>@gcp-sa-artifactregistry.iam.gserviceaccount.com`) for `encryptionKey.gcp` / `gcp.kmsKeyName` |

### Limits

- **No equivalent of the AWS `managed-by` scoping.** GCP IAM conditions can match resource names
  and Resource Manager *tags*, not *labels*. To limit what the provider can touch, give Crossplane
  its own project, or an IAM condition on a repository name prefix.
- Not checked against real GCP: there is no GCP emulator. GCP is covered by render tests only.

## Apps

The connection Secret holds no credentials. In their own role / service account:

- AWS: pull needs `ecr:GetAuthorizationToken` (account-wide) plus `ecr:BatchGetImage` /
  `ecr:GetDownloadUrlForLayer` on the repository; push adds `ecr:InitiateLayerUpload`, `UploadLayerPart`,
  `CompleteLayerUpload`, `PutImage`, `BatchCheckLayerAvailability`. The module's repository policy grants
  these to the ARNs in `aws.repositoryReadAccessArns` / `repositoryReadWriteAccessArns` (same account:
  either side is enough; another account: both sides). With a customer key, `kms:Decrypt` too.
- GCP: `roles/artifactregistry.reader` (pull) / `roles/artifactregistry.writer` (push) on the repository:
  `gcp.members.readers` / `writers`.

## Function permissions

None: the function makes no cloud calls for Registry.
