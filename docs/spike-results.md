# Local environment spike — results (2026-12-11)

Versions: kind v0.33.0, Crossplane 2.5.0 (Helm), provider-aws-s3 / provider-family-aws
v2.10.0 (`xpkg.crossplane.io/crossplane-contrib/*`), aws/aws-emulator LTS latest,
function-pythonic v0.7.1 (local: built from the git tag by `make tools`, Python 3.15).

## What worked

S3 namespaced MRs (`s3.aws.m.upbound.io/v1beta1`): Bucket, BucketPublicAccessBlock,
BucketOwnershipControls, BucketServerSideEncryptionConfiguration, BucketVersioning,
BucketPolicy all reached Ready on aws-emulator; values read back with boto3 matched
(PAB flags, BucketOwnerEnforced, AES256, Enabled, deny-insecure-transport policy, tags).
Deleting the MRs deleted them in the emulator.

## How the emulator is reached (and why)

1. The emulator's TLS cert only covers `localhost`/`127.0.0.1` and is regenerated on
   every start, together with its credentials.
2. The provider (Terraform AWS provider via upjet) reads bucket tags through
   **S3 Control**, whose SDK endpoint rules prefix the account id to the host
   (`000000000000.<host>`); `hostnameImmutable` doesn't stop that, so an IP endpoint
   can't work.
3. Fix: `hack/emulator/certs.sh` creates a stable local CA + cert for
   `aws.emulator.local` and `*.aws.emulator.local`. The `aws-emulator`
   DeploymentRuntimeConfig adds a socat sidecar (TLS terminate with that cert →
   re-encrypt to the emulator Service, emulator cert not verified), `hostAliases` for
   `aws.emulator.local` and `000000000000.aws.emulator.local` → 127.0.0.1, and
   `AWS_CA_BUNDLE` = the local CA.
4. The emulator runs with `--auth off`; credentials in `aws-emulator-creds` are dummies.
5. `ClusterProviderConfig/default`: endpoint `https://aws.emulator.local:9297`,
   `source: Custom`, `hostnameImmutable: true`, explicit `services` list (**without it
   the endpoint is ignored and requests go to real AWS**), skip_* validations,
   `s3_use_path_style: true`.
6. Side effect: `AWS_CA_BUNDLE` replaces the system roots, so a misconfigured endpoint
   fails with `x509: certificate signed by unknown authority` instead of reaching real AWS.

## Gotchas

- The spike ran on kind; the registry now uses OrbStack's local Kubernetes (context
  `orbstack`, shared with other local work). OrbStack k8s runs local Docker images directly,
  so `aws-emulator:local` needs no load step (`imagePullPolicy: Never`).
- Tests reach the emulator from the laptop with
  `kubectl --context orbstack -n aws-emulator port-forward svc/aws-emulator <port>:9297`
  and boto3 `verify=False` against `https://127.0.0.1:<port>`.
- The emulator keeps state in memory; restarting its pod loses all resources.

## function-pythonic facts confirmed from the v0.7.1 source

- ConfigMaps labelled `function-pythonic.package: <dotted.package>` with `<module>.py`
  data keys are importable as `<dotted.package>.<module>`; enabled by
  `--packages-configmaps` (+ `--packages-namespace crossplane-system`), needs RBAC to
  list/watch/patch configmaps.
- `self.requireds.<name>(kind, apiVersion, namespace=, name=, labels=)` → indexable list
  of `RequiredResource` (`.observed`, `.spec`, `.status`, `.metadata`).
- `function-pythonic render xr.yaml composition.yaml --python-path DIR
  --required-resources F --observed-resources F` renders locally.

Verified on the cluster (Crossplane 2.5.0): `labels={}` (empty matchLabels) returns every object
of the kind, cluster-scoped kinds included; ConfigMap packages load as `registry.*`.
