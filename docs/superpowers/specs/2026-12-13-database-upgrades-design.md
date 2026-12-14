# Database engine upgrades in the maintenance window (AWS)

## Why

Raising `engineVersion` on a Database upgraded at once: the composition passed it straight to the MR. Teams want
a version bump in their chart to take effect in the maintenance window, and Aurora to upgrade through a blue/green
deployment so the downtime is a switchover, not an in-place upgrade.

## Decisions (from the request)

- RDS instances: in place, in the window.
- Aurora: `spec.aws.aurora.upgrade.strategy` `BlueGreen` (default) or `InPlace`.
- After a switchover the old cluster (`<name>-old<n>`) is handled per `upgrade.oldCluster`: `Delete` at once,
  `Expire` after `keepFor`, or `Keep` (left running, no longer tracked).
- `applyImmediately: true` skips the wait.

## Approaches

- AWS's own deferral (`applyImmediately: false`): rejected. The Terraform-based provider compares spec and actual
  version, so it would keep re-sending the change; Aurora major upgrades ignore it; and blue/green has no
  provider resource for Aurora clusters.
- Function holds the version (chosen): like Cache's maintenance updates, the function decides in the window.
  The MRs carry the version AWS runs until the window opens; blue/green runs from the function with boto3.

## Design

`python/registry/xrds/database/upgrade.py`:

- `Plan` (pure, no AWS calls) compares the target with `engineVersionActual` at the target's precision ("17"
  vs "17.2"). Pending only when the target is newer. In place: the target is rendered in the window (or once
  `status.aws.upgrade.state` is `Upgrading`), with `applyImmediately` (and `allowMajorVersionUpgrade` for a
  major when the consumer allowed it); otherwise the MR keeps its current spec version. Blue/green: always held;
  after the switchover AWS reports the new version and the hold ends.
- `act()` makes the AWS calls (never on a pass whose requirements are pending) and publishes
  `status.aws.upgrade`. Blue/green: create the deployment as soon as the target is set and the new parameter
  groups exist (green syncs ahead of the window), switch over when `AVAILABLE` and in the window, then delete the
  deployment record (`DeleteTarget` false: both clusters stay) and record the old cluster. Errors go to
  `status.aws.upgrade.message`; the XR never fails over them.
- Old cluster deletion: deletion protection off, member instances deleted, then the cluster with a final
  snapshot (none under `deletionPolicy: Force`). One step per reconcile.
- Window: the observed MR's `maintenanceWindow` / `preferredMaintenanceWindow` (covers AWS-assigned windows), else
  the spec's.
- Parameter / option groups have immutable family / major version: `versioned()` keeps the observed group whose
  value matches, else creates `<key>-<value>` named `<base>-<value>` next to it. `keep_old()` re-desires the old
  groups while the upgrade or the old cluster may use them; with `oldCluster: Keep` they stay observe-only
  (base class `observe_only`), so Crossplane never deletes a group the kept cluster uses.

Permissions: `xrds/database/iam/function-policy.json`; the green copy's create/promote actions can't be scoped
(IAM.md).

## Left out

- GCP (Cloud SQL applies version changes at once; untouched).
- Blue/green for RDS instances (the module's `blueGreenUpdate` remains, provider-driven).
- Aurora PostgreSQL logical replication is not switched on for the consumer: it needs a reboot; the failure
  is reported with AWS's reason.
