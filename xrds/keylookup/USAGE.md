# KeyLookup — Usage

## Spec

| Field | Required | Description |
|-------|----------|-------------|
| `spec.provider` | yes | `aws` or `gcp` |
| `spec.aws.region` | yes (aws) | KMS keys are regional; the key must be in the region of the resources that use it |
| `spec.aws.alias` | one of alias/keyId/tags | alias name, `alias/platform-data` (the `alias/` prefix may be left out) |
| `spec.aws.keyId` | one of alias/keyId/tags | key id or key ARN |
| `spec.aws.tags` | one of alias/keyId/tags | tags the key must carry, all of them |
| `spec.gcp.location` | yes (gcp) | key ring location, e.g. `us-central1` |
| `spec.gcp.keyRing` | yes (gcp) | key ring name |
| `spec.gcp.name` | yes (gcp) | crypto key name |
| `spec.gcp.project` | no | default: the registry setting `gcpProject` (chart value `gcp.project`) |

Every AWS field you set must match the same key; exactly one key must match.

## Examples

### Minimal

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: KeyLookup
metadata:
  name: platform-key
  namespace: default
spec:
  provider: aws
  aws:
    region: us-east-1
    alias: alias/platform-data
```

### Full

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: KeyLookup
metadata:
  name: platform-key
  namespace: default
spec:
  provider: aws
  aws:
    region: us-east-1
    alias: alias/platform-data          # every field set must match the same key
    tags:
      purpose: data
      owner: platform
```

### GCP

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: KeyLookup
metadata:
  name: platform-key
  namespace: default
spec:
  provider: gcp
  gcp:
    location: us-central1
    keyRing: platform
    name: data
    # project: my-project               # default: the registry setting gcpProject
```

### Used by a Bucket or Cache

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Bucket
metadata: { name: assets, namespace: default }
spec:
  name: example-assets
  provider: aws
  encryptionKeyRef: { name: platform-key }   # SSE-KMS with the looked-up key
  aws: { region: us-east-1 }
```

The consumer's `encryptionKey.<cloud>` becomes the lookup's `status.aws.keyArn` /
`status.gcp.keyName`. If `encryptionKey.<cloud>` is also set (by the consumer or a Guardrail
lock), it must be the same key (key or alias ARN), else the XR is rejected. While the lookup
is missing or not ready, the consumer composes nothing new, keeps what exists, and reports
`Waiting for KeyLookup platform-key: <reason>`. To make every Bucket in a namespace use it, the
platform team locks it in a Guardrail:

```yaml
spec:
  target: { kind: Bucket }
  locked:
    encryptionKeyRef: { name: platform-key }
```

### In a Helm chart

The lookup is usually a namespace-level object. Ship it in the platform's namespace chart,
or in an app chart guarded by a value, so two releases don't fight over it:

```yaml
{{- if .Values.encryptionKey.create }}
apiVersion: platform.zcentric.com/v1alpha1
kind: KeyLookup
metadata: { name: {{ .Values.encryptionKey.name }} }
spec:
  provider: aws
  aws: {{- toYaml .Values.encryptionKey.aws | nindent 4 }}
{{- end }}
```

## Status

| Field | Description |
|-------|-------------|
| `status.found` | exactly one usable key matched at `lastChecked` |
| `status.message` | `Found <alias or ARN / key name>`, or why not (`0 keys match …`, `… can't encrypt data at rest: its state is PendingDeletion`) |
| `status.lastChecked` | when KMS was last asked; at most every 5 minutes for an unchanged spec |
| `status.aws.keyArn`, `keyId` | the key |
| `status.aws.aliasName`, `aliasArn` | the alias you asked for, else the key's first alias, else empty |
| `status.aws.keyState`, `multiRegion`, `region` | key state (`Enabled` when found), multi-Region key, region |
| `status.gcp.keyName` | `projects/<p>/locations/<l>/keyRings/<r>/cryptoKeys/<k>` |
| `status.gcp.keyRing`, `location`, `projectId` | where it is |
| `status.gcp.primaryVersionState`, `protectionLevel` | `ENABLED` when found; `SOFTWARE` / `HSM` / `EXTERNAL` |

A failed KMS call keeps the last good result and retries; the XR stays Ready.

## Deletion

Deleting a `KeyLookup` deletes nothing in the cloud. XRs that reference it keep their
resources and key, and report `Waiting for KeyLookup <name>: not found` until it is back.
