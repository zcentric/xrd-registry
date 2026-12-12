---
name: custom-xrd
description: Design and build a team's own XRD that composes the registry's XRDs (Bucket, Queue, Cache, lookups) into one higher-level resource, e.g. "a bucket that sends creation events to a queue". Asks the design questions first, then writes the definition, inline function-pythonic composition, example XR, README and render test. Use when someone wants to combine registry XRDs, build a custom/team/app XRD on top of the registry, or wire one registry resource to another.
---

# custom-xrd

A **custom XRD** belongs to a team, not to the registry. It composes registry XRs (never raw cloud
resources), so Guardrails, org tags, deletion rules and IAM tag scoping keep working. The reference
implementation is `examples/upload-events/` (Bucket → Queue on object events): read its
`composition.yaml` and `README.md` before writing anything.

If the request is a new cloud **concept** (an RDS database, a VPC), that's `new-xrd`, not this. If a
registry XRD lacks a field the design needs, add it there first (`new-xrd`/`add-cloud` rules), don't
work around it with raw MRs.

## 1. Find out what's available

```bash
ls xrds/                                    # registry kinds
grep -n "^  [a-z]" xrds/<kind>/definition.yaml   # or read xrds/<kind>/USAGE.md: fields, status, connection keys
```

Note for each XRD you'll use: which clouds it supports, which `status` fields carry the ids you'll
wire (e.g. Queue `status.aws.queueArn`/`queueUrl`, `status.gcp.topic`), and its connection Secret keys.

## 2. Ask the design questions

Ask with AskUserQuestion, one batch of up to 4, only what the request and the registry don't answer.
Put your recommendation first, marked "(Recommended)". The usual ones:

| Question | Recommended default |
|----------|---------------------|
| **Clouds**: aws, gcp, both? Only clouds every composed XRD supports. | what the request names; else aws |
| **Kind and API group**: team's own group, never `platform.zcentric.com`. | `<Thing>` (e.g. `UploadBucket`), group `<team>.example.com` → ask for the real one |
| **What the consumer sets** vs what you fix in the composition. Expose only what differs between apps (name, region, filters). | name, region + the 1-3 knobs the request mentions |
| **Wiring**: which events/messages, filters, direction (bucket→queue, queue→consumer). | the module default (S3 `s3:ObjectCreated:*`) |
| **Extras**: DLQ, encryption key (`encryptionKeyRef` → a `KeyLookup`), network (`networkRef` → `NetworkLookup`). | DLQ on for queues; others only if asked |
| **deletionPolicy**: pass through to the children or leave unset? | optional passthrough, no default, so the Guardrail default applies |
| **Where it lives**: the team's repo/chart, or `examples/` here as a reference? | the team's repo; `examples/<name>/` only for registry examples |

Then play back the design in ~10 lines (XR fields → children → wiring → status/Secrets) and get a yes
before writing files.

## 3. Rules (each one bit us in `upload-events`)

1. **Compose registry XRs only.** Their Guardrails, org tags and the provider IAM's `managed-by` scoping
   then apply. A raw MR from a team XRD bypasses all three.
2. **Inline Python, no registry imports.** `composition.yaml` holds the class in `composite: |`
   (function-pythonic `BaseComposite`). The team's chart can't rely on the registry's Python package.
3. **One writer per policy.** A queue/topic policy is replaced whole. Let the target XR own it
   (Queue `aws.queuePolicyStatements` allowing the source) and switch the other side's off
   (Bucket `notification.createSqsPolicy: false`). Two writers overwrite each other forever.
4. **Order by readiness.** When the cloud validates the link at creation (S3 checks it may deliver to
   the queue), add the dependent config only once the target XR is Ready. **Once added, keep it** even if
   the target goes briefly not Ready: check whether it's already in the observed child spec.
5. **Never drop a child.** Every reconcile desires every child; a child missing from the desired state
   is deleted by Crossplane. Gate *fields*, not whole resources, on readiness.
6. **Wire through status, with plain ids when known.** Values you can derive (bucket ARN
   `arn:aws:s3:::<name>`, GCP topic `projects/<p>/topics/<name>`) are computed, not waited for. Others
   come from the child's `status` once present.
7. **Predictable names.** Set each child's `metadata.name` to the XR's `metadata.name` (distinct kinds
   can share it), so apps know the Secrets: `<kind>-<name>` (e.g. `bucket-invoices`, `queue-invoices`).
   Give cloud names a role suffix when one XR makes two of a kind (`<name>-events`).
8. **Don't restate policy.** Leave `deletionPolicy`, encryption, public-access settings unset unless the
   consumer chose them: Guardrail defaults and locks fill them in. A Guardrail rejection shows on the
   child XR (`kubectl get bucket <name>` → Synced=False); surface it in your `status.message`.
9. **Status for humans.** `status.message` says what it's waiting for ("Waiting for the queue"), plus the
   few ids the app needs. No secrets in status; apps read the children's Secrets.
10. **Schema hygiene.** Same shared field rules as the registry where they apply: `name` pattern and
    immutable (CEL `self == oldSelf`), no schema defaults for things a Guardrail might default.

## 4. Write the files

Copy `examples/upload-events/` as the starting point:

| File | What |
|------|------|
| `definition.yaml` | `apiextensions.crossplane.io/v2`, `scope: Namespaced`, the team's group/kind, fields from step 2 |
| `composition.yaml` | one step, `function-pythonic`, `composite: \|` inline class |
| `xr.yaml` | a working XR |
| `README.md` | diagram, fields, which Secrets the app reads, "How it fits together" (rules 3-7 as they apply), what stays enforced |

## 5. Test

- **Render** (no cluster): `tests/xrds/test_example_<name>_render.py`, loading the inline script from
  `composition.yaml` and calling `harness.run(xr, script, observed={...})`. Cover: first render (children
  present, dependent config absent, waiting message); target Ready → config added and wired; target
  not Ready but config already live → kept; deletionPolicy passthrough. Test file **basenames must be
  unique** across `tests/` (pytest collides otherwise).
  Run: `.venv/bin/pytest tests/xrds/test_example_<name>_render.py`.
- **e2e** (only for registry examples, OrbStack only, `--context orbstack`): copy
  `tests/e2e/test_example_upload_events.py`; apply definition+composition, create the XR, wait Ready,
  then prove the behaviour end to end in aws-emulator (e.g. put an object, receive the event). Use
  `deletionPolicy: Delete` so cleanup leaves nothing behind. Use the `xrd-test` skill for running.
- `make test` stays green (`> file; echo $?`, don't pipe make through `tail`).

## 6. Finish

For an example in this repo: link it from the root `README.md` "Building on the registry". Tell the user
the design (fields, children, wiring), which Secrets their app reads, test results, and anything not
tested (e.g. GCP or SNS/Lambda paths are render-only locally).
