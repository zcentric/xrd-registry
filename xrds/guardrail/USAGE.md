# Guardrail — Usage

| Field | Description |
|-------|-------------|
| `spec.target.kind` | Registry kind, e.g. `Bucket`. Required. |
| `spec.namespaceSelector.matchLabels` | Apply only to XRs in namespaces carrying all these labels. Omit for all namespaces. |
| `spec.locked` | Nested consumer spec paths → the only allowed value, e.g. `aws: {blockPublicAcls: true}`. Consumer sets another value → rejected. Unset → filled in. |
| `spec.defaults` | Nested consumer spec paths → value used when unset. Consumer may override. |
| `spec.forbidden` | `"<dotted.path>": [values]` → rejected if the consumer uses one, e.g. `aws.acl: [public-read]`. |
| `spec.deletionPolicy.allowed` | Allowed `deletionPolicy` values. |
| `spec.deletionPolicy.default` | Used when the XR leaves `deletionPolicy` unset (otherwise `Retain`). |
| `spec.exceptions[]` | `name`, `match.name` (regex, full match on the XR's `spec.name`), optional `match.namespaces`, `ignore` (keys from `locked`/`forbidden`, prefixes allowed, or `deletionPolicy`), `reason`. A matched exception turns ignored locks into defaults. |

Paths are always the **consumer's** field paths (what app teams write under `spec`),
never cloud resource fields. Every XRD exposes all its reference module's inputs, so
anything the module can configure can be locked.

## Rules

- Several Guardrails may target the same kind; all apply. Two that lock the same path
  to different values (or set different `deletionPolicy.default`) → targeted XRs get
  `GuardrailConflict`.
- An invalid Guardrail (unknown path, bad regex, `ignore` key not in locked/forbidden,
  unknown target) shows `VALID=false` and **blocks** every XR it targets
  (`GuardrailInvalid`) until fixed — fail closed.
- Changing a Guardrail affects existing XRs on their next reconcile: an XR that now
  violates it stops being updated (its cloud resources stay as they are) and reports why.

## Status

| Field | Description |
|-------|-------------|
| `status.valid` | All checks passed. |
| `status.problems` | What is wrong. |
| `status.message` | Summary. |

```bash
kubectl get guardrails
```
