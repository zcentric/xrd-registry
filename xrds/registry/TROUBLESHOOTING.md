# Registry — Troubleshooting

Commands assume the local cluster; on a real cluster use its context explicitly.

```bash
K="kubectl --context orbstack"
$K get registries.platform.zcentric.com -n <ns>
$K describe registries.platform.zcentric.com <xr> -n <ns>   # status.message, conditions, events
$K get managed -n <ns>                                      # composed resources
$K describe <mr-kind> <mr> -n <ns>                          # provider error
```

`registry` may clash with other short names: use the full name `registries.platform.zcentric.com` for the XR.

## Common states

| Message / condition | Cause | Fix |
|---------------------|-------|-----|
| `spec.aws is required when provider is aws` | missing cloud block | add `spec.aws` with `region` (or `spec.gcp` with `location`) |
| `GuardrailViolation: …` | a field is locked to another value, a value is forbidden, or the deletionPolicy isn't allowed | change the XR, or ask the platform team for an exception in the named Guardrail |
| `GuardrailConflict` / `GuardrailInvalid` | two Guardrails disagree / a Guardrail is broken | platform team: `kubectl get guardrails`, read status |
| `InvalidSpec: spec.encryptionKey.<cloud>: the key is in …, this resource in …` | KMS keys are regional | use a key in the repository's region / location; platform: scope the Guardrail per region |
| `InvalidSpec: aws.repositoryKmsKey needs aws.repositoryEncryptionType KMS` | a key with `AES256` (or no type) | set `repositoryEncryptionType: KMS`, or use `spec.encryptionKey.aws`, which sets both |
| `InvalidSpec: aws.repositoryType public: …` | ECR Public is us-east-1 only and has no encryption settings | `aws.region: us-east-1`, no key; or a private repository |
| `InvalidSpec: aws.repositoryPolicy is required when aws.createRepositoryPolicy is false` | no policy to attach | give `repositoryPolicy`, or `attachRepositoryPolicy: false` |
| `InvalidSpec: spec.immutableTags: tags exist only in DOCKER repositories` | `immutableTags` on a non-DOCKER GCP repository | drop `immutableTags` |
| `InvalidSpec: spec.name '…': Artifact Registry repository ids start with a letter` | GCP naming | rename (`spec.name` is immutable: a new XR) |
| `InvalidSpec: gcp.members: keys must be readers and/or writers` | another key under `members` | use `readers` / `writers` |
| `RepositoryPolicy` / `LifecyclePolicy` / IAM members appear one reconcile after the repository | the policy names the repository's account; IAM members name the created repository | normal |
| `Repository` MR not deleted, `RepositoryNotEmptyException` | `deletionPolicy: Delete` and images remain | delete the images, or switch to `Force` (deletes them) |
| The KMS repository fails to create, `AccessDenied` on `kms:CreateGrant` | the key policy doesn't let the provider's role use the key through ECR | IAM.md "Limits" |

## Changing immutable settings

`aws.region`, `aws.repositoryType`, `gcp.location`, `gcp.format` and `gcp.mode` are immutable in the schema;
the encryption settings can't change in either cloud. Create a new Registry, copy the images
(`crane copy`, `gcrane`), move consumers, then delete the old one.

## Deletion didn't delete

`deletionPolicy: Retain` (the default) leaves resources in the cloud. See USAGE.md "Deletion".

## aws-emulator gaps

- The emulator does not evaluate IAM or repository policies: e2e checks the policy document is set, not
  that it's enforced.
- Repository ARNs and URLs use the emulator's account `000000000000`.
- ECR Public is not exercised by e2e.
