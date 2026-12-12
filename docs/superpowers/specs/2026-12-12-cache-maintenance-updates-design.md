# Cache: apply pending updates in the maintenance window

Approved 2026-12-12.

## Why

Patches don't always reach a cache on their own. On AWS, an ElastiCache service update marked
"Auto-update after due date: no" is never applied unless someone applies it. On GCP, Memorystore
applies Google's scheduled maintenance in the window, but newer self-service maintenance versions
wait until someone picks one. Teams want one switch: "apply whatever is pending, in my window".

## Shape

Root field `spec.applyUpdatesInMaintenanceWindow: bool`. Unset or `false` keeps today's
behaviour. `true` needs `spec.maintenanceWindow` (CEL). Like every root field, Guardrails can
lock or default it.

On each reconcile that falls inside the window (Crossplane re-checks about every minute, the
window is one hour), and only once requirements are fetched:

| Cloud / product | What happens |
|-----------------|--------------|
| AWS (replication group, or standalone cluster) | The function lists `DescribeUpdateActions` (service update `available`, action `not-applied`/`stopped`) for this group/cluster and calls `BatchApplyUpdateAction` for each. Also maps to `aws.autoMinorVersionUpgrade: true` (not memcached); a value the consumer set wins. |
| GCP Redis Cluster, Valkey | `availableMaintenanceVersions` from the MR status; the newest goes into `forProvider.maintenanceVersion`, which GCP applies at once. |
| GCP Redis | Same, but the MR doesn't report the available versions, so the function reads them from the Memorystore API (`instances.get`). |
| GCP Memcached | Ignored: no self-service maintenance (Google applies its scheduled maintenance anyway). Rejecting it would make a Guardrail default reject every Memcached cache. |

Once a GCP version is applied, it stays the desired version outside the window, so nothing
reverts. A `gcp.valkey.maintenanceVersion` the consumer set wins and is left alone.

`status.maintenance`: `lastChecked`, `applied` (AWS update names / GCP version), `message`.
It is republished unchanged outside the window. A cloud error goes into `message` and does not
fail the XR.

## Decision: the function calls AWS directly

This is the first resource XRD whose function changes the cloud. Neither provider-aws nor
Terraform can apply service updates, so the alternative was GCP-only. The function role gets
`elasticache:DescribeUpdateActions` (read) and `elasticache:BatchApplyUpdateAction`, scoped by
`aws:ResourceTag/managed-by` (`xrds/cache/iam/function-policy.json`). On GCP, the function needs
`redis.instances.get`.

## Not done

- e2e: aws-emulator's support for update actions is unknown, so this is unit/render-tested only.
- A reconcile that never lands in the window (e.g. Crossplane down for the hour) skips that week.
