# Customer-managed keys: `encryptionKey`, `encryptionKeyRef` and KeyLookup

Approved 2026-12-12.

## Why

The platform team wants every Bucket and Cache encrypted with its own KMS key, chosen in a
Guardrail, not by each app team.

## Shape

- Root field `spec.encryptionKey: { aws, gcp }` on Bucket and Cache. Each XR uses its own
  cloud's entry, because a Guardrail can't target one cloud and a key belongs to one cloud.
  - Bucket: `aws` → default encryption SSE-KMS with the key.
  - Cache: `aws` → at-rest encryption + `kmsKeyArn` (key ARN only; ElastiCache takes no
    alias); `gcp` → Redis `customerManagedKey`, Redis Cluster / Valkey `kmsKey`. Memcached is
    rejected (no CMEK on either cloud).
  - `core/keys.key_for` checks the shape, and that the key's region matches the resource's.
    Keys are regional, so a mismatch is a clear InvalidSpec now instead of a provider error later.
- A Guardrail locks `encryptionKey` (one key; one Guardrail per region, picked by the user:
  "option 1"). A Guardrail default on a cloud field (the Bucket baseline's AES256) gives way to
  the root field.
- `spec.encryptionKeyRef: { name }` names a **KeyLookup** in the namespace. The base resolves
  it before the root-field mapping (`core/keys.resolve_ref`): the lookup's key fills
  `encryptionKey.<cloud>`. A key already set must be the same key, by key or alias ARN. While the
  lookup isn't ready the XR waits and keeps what exists, like `networkRef`. Locking
  `encryptionKeyRef.name` makes one Guardrail work in every region, because each namespace's
  lookup finds the alias in its own region.
- **KeyLookup** (data source, NetworkLookup's loop): AWS by `alias` / `keyId` / `tags`, all of
  which must match one key; GCP by path. It is found only when the key is customer-managed,
  enabled and symmetric encrypt/decrypt.

## Not done

- The Bucket deny-other-keys policy (`attachDenyIncorrectKmsKeySse`) is not turned on: the
  module's policy also denies uploads that send no key header.
- GCP is render-tested only.
