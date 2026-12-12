# __KIND__

<One paragraph: what this gives an app team and when to use it.>

## Minimal example

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: __KIND__
metadata: { name: example, namespace: my-team }
spec:
  name: my-team-example
  provider: aws
  aws:
    region: us-east-1
```

## What gets created

| Cloud | Resources |
|-------|-----------|
| aws | <MR kinds and what each is for> |

Modelled on `<module>@<version>` (see [reference.yaml](reference.yaml)).

## Guardrails (cannot be changed)

- <plain-words guardrail, e.g. "The bucket can never be public.">

## Dependencies

<None | "Needs a `VpcLookup` in the same namespace (`spec.aws.network.vpcLookupRef.name`)".>

See [USAGE.md](USAGE.md), [IAM.md](IAM.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
