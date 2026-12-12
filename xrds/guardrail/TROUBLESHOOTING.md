# Guardrail — Troubleshooting

```bash
K="kubectl --context kind-xrd-registry"
$K get guardrails                 # TARGET, VALID, MESSAGE
$K get guardrail <name> -o yaml   # status.problems
```

| Symptom | Cause | Fix |
|---------|-------|-----|
| `VALID=false`, `unknown path aws.x for Bucket` | typo or field not in the XRD | use the consumer path from the XRD's USAGE.md |
| `target kind X: no such XRD in the registry` | wrong `target.kind` or XRD not installed | fix kind / enable the XRD in the chart |
| `exception …: ignore key … is not in locked or forbidden` | exception refers to nothing | match the key to a `locked`/`forbidden` path |
| XRs report `GuardrailConflict` | two Guardrails lock one path differently | make them agree or narrow one with `namespaceSelector` |
| XRs report `GuardrailInvalid` | a Guardrail targeting them is invalid | fix it (fail-closed by design) |
| A lock doesn't seem to apply | XR is in a namespace the `namespaceSelector` excludes, or an exception matched | check the XR's `status.guardrails.applied` / `.exceptions` |
