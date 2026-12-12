# XRD Registry

Crossplane v2 XRDs (`platform.zcentric.com/v1alpha1`) for app teams: a short,
cross-cloud spec in your Helm chart, platform policy enforced underneath.

- How XRDs are built and tested: [AGENTS.md](AGENTS.md)
- Design: [docs/superpowers/specs/2026-12-11-xrd-registry-design.md](docs/superpowers/specs/2026-12-11-xrd-registry-design.md)

## XRDs

| Kind | Clouds | Type | Docs |
|------|--------|------|------|
| [Bucket](xrds/bucket/README.md) | aws | resource | README, USAGE, IAM, TROUBLESHOOTING |
| [Cache](xrds/cache/README.md) | aws, gcp | resource (needs a NetworkLookup) | README, USAGE, IAM, TROUBLESHOOTING |
| [NetworkLookup](xrds/networklookup/README.md) | aws, gcp | data source | README, USAGE, IAM, TROUBLESHOOTING |
| [KeyLookup](xrds/keylookup/README.md) | aws, gcp | data source | README, USAGE, IAM, TROUBLESHOOTING |
| [Guardrail](xrds/guardrail/README.md) | — | platform policy (cluster-scoped) | README, USAGE, IAM, TROUBLESHOOTING |
