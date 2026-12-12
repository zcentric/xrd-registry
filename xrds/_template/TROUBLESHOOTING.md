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
| `GuardrailViolation: …` | a field is locked to another value, a value is forbidden, or the deletionPolicy isn't allowed | change the XR, or ask the platform team for an exception in the named Guardrail |
| `GuardrailConflict` / `GuardrailInvalid` | two Guardrails disagree / a Guardrail is broken | platform team: `kubectl get guardrails`, read status |
| <XRD-specific> | | |

## Deletion didn't delete

`deletionPolicy: Retain` (the default) leaves resources in the cloud. See USAGE.md "Deletion".

## aws-emulator gaps

<APIs/fields the local emulator doesn't implement for this XRD and which e2e assertions are xfail because of it.>
