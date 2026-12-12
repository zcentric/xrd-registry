# __KIND__ — Usage

## Shared fields

| Field | Required | Default | Description |
|-------|----------|---------|-------------|
| `spec.name` | yes | | Name for every composed resource. Lowercase, digits, `-`, 3–63 chars. Immutable. |
| `spec.provider` | yes | | `aws`. Immutable. |
| `spec.tags` | no | `{}` | Tags/labels. `managed-by`, `xr-namespace`, `xr-name` are set by the platform and always win. |
| `spec.deletionPolicy` | no | `Retain` | See [Deletion](#deletion). |
| `spec.writeConnectionSecretToRef.name` | no | `__NAME__-<metadata.name>` | Name of the Secret apps read. See [Connection Secret](#connection-secret). |

## `spec.aws`

<Generated from reference.yaml `supported` variables: field | type | default | maps to (module variable) | description.>

Not available (locked by guardrails or unsupported): <list from reference.yaml with reasons>.

## Examples

### Minimal
<examples/minimal.yaml>

### Full
<examples/full.yaml>

### Baseline Guardrail
<examples/guardrail-baseline.yaml, verbatim; an XR that passes it; one it rejects, with the status message>

### In a Helm chart

```yaml
# templates/__NAME__.yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: __KIND__
metadata:
  name: {{ .Release.Name }}
spec:
  name: {{ .Release.Name }}-{{ .Release.Namespace }}
  provider: {{ .Values.__NAME__.provider | default "aws" }}
  aws: {{- toYaml .Values.__NAME__.aws | nindent 4 }}
```

## Connection Secret

Keys the composition writes to `__NAME__-<metadata.name>` for apps (`c.publish_connection`).

## Deletion

| `deletionPolicy` | While it exists | When the XR is deleted |
|------------------|-----------------|------------------------|
| `Delete` | no deletion protection | deleted in the cloud |
| `Retain` (default) | deletion protection on where supported | **left in the cloud** |
| `Force` | no deletion protection | deleted, protection and non-empty checks bypassed — data loss |

To delete a `Retain` resource: set `deletionPolicy: Delete` (or `Force`), wait until
the XR is `SYNCED=True`, then delete the XR. With Helm: `helm upgrade` with the new
value, then `helm uninstall`.

<Note any deletionPolicy values forbidden for this XRD.>

## Status

| Field | Description |
|-------|-------------|
| `status.message` | Human-readable state / error |
| `status.id` | <primary cloud ID> |
| `status.aws.*` | <ARN, endpoints, …> |
