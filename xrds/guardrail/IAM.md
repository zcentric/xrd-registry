# Guardrail — IAM

No cloud permissions: a Guardrail composes nothing.

Kubernetes RBAC is what makes guardrails trustworthy: only the platform team may
create/update/delete `guardrails.platform.zcentric.com` (cluster-scoped). App teams
need at most `get`/`list` to see why their XR was rejected.

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata: { name: guardrails-viewer }
rules:
- apiGroups: [platform.zcentric.com]
  resources: [guardrails]
  verbs: [get, list, watch]
```
