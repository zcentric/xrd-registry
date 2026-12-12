# __KIND__ — Troubleshooting

Commands assume the local cluster; on a real cluster use its context explicitly.

```bash
K="kubectl --context kind-xrd-registry"
$K get __PLURAL__ -n <ns>
$K describe __NAME__ <xr> -n <ns>        # status.message, conditions, events
$K get managed -n <ns>                    # composed resources
$K describe <mr-kind> <mr> -n <ns>        # provider error
```

## Common states

| Message / condition | Cause | Fix |
|---------------------|-------|-----|
| `spec.aws is required when provider is aws` | missing cloud block | add `spec.aws` |
| `GuardrailViolation: …` | a forbidden value was requested | the value is not allowed by platform policy |
| <XRD-specific> | | |

## Deletion didn't delete

`deletionPolicy: Retain` (the default) leaves resources in the cloud. See USAGE.md "Deletion".

## aws-emulator gaps

<APIs/fields the local emulator doesn't implement for this XRD and which e2e assertions are xfail because of it.>
