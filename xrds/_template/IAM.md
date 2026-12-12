# __KIND__ — IAM

Crossplane acts in the AWS account it runs in via `ClusterProviderConfig/default`
(IRSA / EKS Pod Identity on the provider pods).

## Provider policy: [iam/provider-policy.json](iam/provider-policy.json)

Changes and deletes only on resources tagged `managed-by=crossplane` (AGENTS.md "Provider IAM").
One row per statement: what it allows and what scopes it. Say which grants cannot be scoped by
tag, and why.

| Statement | Allows | Scoped by |
|-----------|--------|-----------|
| `Read` | `<svc>:Describe*` | — (reads only) |
| `CreateOnlyTagged` | `<svc>:Create…` | request carries `managed-by=crossplane` |
| `ManageOnlyTagged` | `<svc>:Modify…`, `Delete…`, tags | resource's `managed-by=crossplane` tag |

## Function permissions (data sources only)

<For Lookup XRDs: read actions the function-pythonic pod needs, e.g. `ec2:DescribeVpcs`. Otherwise "None.">
