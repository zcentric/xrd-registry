# __KIND__ — IAM

Crossplane acts in the AWS account it runs in via `ClusterProviderConfig/default`
(IRSA / EKS Pod Identity on the provider pods).

## AWS — provider permissions

| Provider | Actions | Resource |
|----------|---------|----------|
| provider-aws-<svc> | `<svc>:<Action>`, … | `arn:aws:<svc>:::<pattern>` |

Minimal policy:

```json
{ "Version": "2012-10-17", "Statement": [ { "Effect": "Allow", "Action": [], "Resource": [] } ] }
```

## Function permissions (data sources only)

<For Lookup XRDs: read actions the function-pythonic pod needs, e.g. `ec2:DescribeVpcs`. Otherwise "None.">
