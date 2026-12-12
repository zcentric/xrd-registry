# KeyLookup

A read-only lookup of an existing customer-managed encryption key: one KMS key (AWS) or one
Cloud KMS crypto key (GCP). It publishes the key's ARN or resource name, and what state it is
in. It creates nothing; keys stay owned by whoever manages them (usually the platform or
security team, in Terraform or by hand).

`Bucket`, `Cache` and `Queue` take their key from it with `encryptionKeyRef: { name: <lookup> }`: the
key becomes their `encryptionKey.<cloud>`. You declare the key once per namespace instead of
copying ARNs into every XR, and because a lookup is per namespace (and so per region), a
Guardrail can lock `encryptionKeyRef.name: platform-key` for every namespace even when they
run in different regions: each namespace's `platform-key` finds the alias in its own region.

## Minimal example

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: KeyLookup
metadata:
  name: platform-key
  namespace: default
spec:
  provider: aws
  aws:
    region: us-east-1
    alias: alias/platform-data
```

```bash
kubectl --context orbstack get keylookups -n default
# NAME           PROVIDER   FOUND   MESSAGE
# platform-key   aws        true    Found alias/platform-data
```

## How it finds the key (AWS)

By `alias`, `keyId` (id or ARN) and/or `tags`. Every one you set must match the same key, and
exactly one key must match. With tags only, it lists the region's keys and checks the
customer-managed ones; that is slower, and the result is cached for five minutes like every
lookup.

Only a key that can encrypt data at rest counts as found: customer-managed (not `aws/s3` and
the like), `Enabled` (not disabled or pending deletion), symmetric `ENCRYPT_DECRYPT`.
Anything else is reported in `status.message` and not published, so a consumer never picks up a
key that is about to disappear.

## How it finds the key (GCP)

By its path: `project` (default: the registry setting `gcpProject`), `location`, `keyRing`,
`name`. The key's purpose must be `ENCRYPT_DECRYPT` and its primary version `ENABLED`.

## What gets created

Nothing. It is a data source.

## Guardrails

None suggested for the lookup itself. The useful Guardrails are on its consumers: lock
`encryptionKeyRef.name` on `Bucket`, `Cache` and `Queue` so every one uses the platform's key (see their
USAGE.md, "Baseline Guardrail").

## Dependencies

None. The function needs read access to KMS; see [IAM.md](IAM.md).

See [USAGE.md](USAGE.md), [IAM.md](IAM.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
