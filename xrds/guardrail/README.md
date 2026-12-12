# Guardrail

Platform-owned policy for registry XRDs. A `Guardrail` is **cluster-scoped**; only the
platform team should be able to create or edit it (grant app teams no RBAC on
`guardrails.platform.zcentric.com`).

It can, for one target kind (`spec.target.kind`), optionally limited to namespaces
with given labels:

- **lock** consumer fields to one value (`locked`) — an XR that sets anything else is
  rejected; unset fields get the locked value;
- **default** fields the consumer leaves unset (`defaults`);
- **forbid** values (`forbidden`);
- restrict **`deletionPolicy`** (`allowed`, `default`);
- grant **exceptions**: for XRs whose `spec.name` fully matches a regex (and optionally
  only in some namespaces), skip named locks/forbids — each with a reason, listed in the
  XR's `status.guardrails.exceptions` for audit.

Rejections are reported by the XR (`Synced=False`, message names the field and the
Guardrail); its existing cloud resources are left untouched.

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Guardrail
metadata: { name: bucket-baseline }
spec:
  target: { kind: Bucket }
  locked:
    aws: { blockPublicAcls: true, attachDenyInsecureTransportPolicy: true }
  forbidden:
    aws.acl: [public-read, public-read-write]
  deletionPolicy: { allowed: [Retain, Delete] }
  exceptions:
  - name: public-website
    match: { name: '^company-.*-site$', namespaces: [web] }
    ignore: [aws.blockPublicAcls, aws.acl]
    reason: Approved public website bucket, SEC-123
```

Each registry XRD ships a suggested baseline in `xrds/<name>/examples/guardrail-baseline.yaml`.

See [USAGE.md](USAGE.md), [IAM.md](IAM.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
