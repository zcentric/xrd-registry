# Cache — IAM

## AWS

Crossplane works in the AWS account it runs in, through `ClusterProviderConfig/default`
(IRSA or EKS Pod Identity on the provider pods). The function needs permissions only for
`applyUpdatesInMaintenanceWindow` (below). The `NetworkLookup` a Cache references needs its own;
see [networklookup/IAM.md](../networklookup/IAM.md).

## Provider policy: [iam/provider-policy.json](iam/provider-policy.json)

One policy for the three providers a Cache uses: elasticache, ec2 and cloudwatchlogs.
**It allows changes and deletes only on resources tagged `managed-by=crossplane`.** Every
resource this XRD creates carries that tag, and consumers cannot set or remove it.

| Statements | Allow | Scoped by |
|-----------|--------|-----------|
| `Read` | `Describe*`/`List*` | — (reads only) |
| `CacheCreateReplicationGroupTagged`, `CacheCreateOthersTagged` | create replication groups, clusters, subnet and parameter groups, with tags | request carries `managed-by=crossplane` |
| `CacheManageOnlyTagged` | modify, scale, delete, retag, and add a member cluster to a replication group | resource's `managed-by=crossplane` tag |
| `CacheUseReferencedResources` | point a cache at an existing subnet, parameter or security group, user group or snapshot (e.g. `default.redis7`, `subnetGroupName` with `createSubnetGroup: false`) | — (using, not changing) |
| `CacheFinalSnapshot` | the final snapshot a `Delete` takes | — (it doesn't exist before the delete) |
| `GlobalDatastoresUntaggable` | modify/delete global replication groups | — **global datastores can't be tagged**; remove this statement if no Guardrail allows `createPrimaryGlobalReplicationGroup` |
| `SecurityGroupCreateTagged`, `SecurityGroupRuleCreateTagged`, `SecurityGroupTagOnCreate` | create the security group and its rules, with tags | request tag; `ec2:CreateTags` only as part of those creates (`ec2:CreateAction`) |
| `SecurityGroupManageOnlyTagged` | add/remove rules, delete, retag | security group's or rule's tag |
| `SecurityGroupInAnyVpc`, `SecurityGroupRulePrefixLists` | create the group in a VPC; reference a prefix list | — (using, not changing) |
| `LogGroupCreateOnlyTagged`, `LogGroupManageOnlyTagged` | log groups under `/aws/elasticache/` | request tag on create, resource tag afterwards |
| `LogDelivery`, `ServiceLinkedRole` | ElastiCache log delivery; its service-linked role | no resource / `iam:AWSServiceName` |
| `KeepManagedByTag`, `NoOtherManagedByValue`, `NoClaimingOthers` (Deny) | — | `managed-by` can't be removed or changed to another value; resources tagged `managed-by=<something else>` can't be retagged |

The auth token is read from a Kubernetes Secret by the provider, not from AWS.

### Limits

- **Security groups are fully protected.** EC2 allows tagging only as part of a create, so
  the role cannot take over another security group.
- **ElastiCache and CloudWatch Logs have no such key.** A compromised provider could tag an
  *untagged* replication group, subnet group, parameter group, or a log group under
  `/aws/elasticache/`, as `managed-by=crossplane`, and then manage it. Two mitigations:
  - tag resources owned elsewhere `managed-by=<owner>`, which `NoClaimingOthers` protects;
  - add an SCP that denies `elasticache:AddTagsToResource` and `logs:TagResource` with
    `aws:RequestTag/managed-by` to everyone but the provider role.
- `kmsKeyArn` (or `spec.encryptionKey.aws`): the key policy must allow the provider role `kms:CreateGrant` and
  `kms:DescribeKey`. Grant those in the key policy, scoped to that key.
- Not checked against real AWS: aws-emulator does not evaluate IAM. `make iam-check` checks
  every action, resource and condition key against AWS's IAM reference
  (`hack/iamcheck.py`). e2e checks that the replication group, subnet group and security
  group carry the tag.

## GCP

Crossplane works in the GCP project of `ClusterProviderConfig/default` (provider-gcp, e.g.
GKE Workload Identity on the provider pods). Give its service account, in that project:

| Role | For |
|------|-----|
| `roles/redis.admin` | Memorystore for Redis instances and Redis Cluster (`gcp.redis`, `gcp.redisCluster`) |
| `roles/memorystore.admin` | Memorystore for Valkey (`gcp.valkey`) |
| `roles/memcache.admin` | Memorystore for Memcached (`gcp.memcache`) |
| `roles/compute.networkAdmin` on the network's project | only with `serviceConnectionPolicies` (Redis Cluster, Valkey): creating the PSC service connection policy. Without it, the platform team creates the policy once per network and region, and caches only use it |

Grant only the roles for the products your Guardrails allow.

### Limits

- **No equivalent of the AWS `managed-by` scoping.** GCP IAM conditions can match resource
  names and Resource Manager *tags*, not *labels*, so the `managed-by=crossplane` label every
  resource gets cannot scope the role. To limit what the provider can touch, give Crossplane its
  own project (or folder), or an IAM condition on resource name prefixes
  (`resource.name.startsWith("projects/<p>/locations/<region>/instances/<prefix>")`) if your
  cache names share a prefix.
- Redis `authEnabled`: the AUTH string reaches the cluster only as the connection Secret
  `<metadata.name>-auth`; restrict who can read Secrets in the namespace.
- Not checked against real GCP: there is no GCP emulator. GCP is covered by render tests only.

## Connection Secret

Crossplane reads the Secret `aws.authTokenSecretRef` names (in the XR's namespace) to copy the
token into the connection Secret; Crossplane's own role already allows that. Anyone who can read
Secrets in the namespace can read the token from either Secret, so keep that to the app.

## Function permissions: [iam/function-policy.json](iam/function-policy.json)

Only for `applyUpdatesInMaintenanceWindow: true` on AWS. Neither provider-aws nor Terraform can
apply ElastiCache service updates, so the function applies them itself, with the function
pod's role (`function.serviceAccountAnnotations`, IRSA).

| Sid | Allows | Scope |
|-----|--------|-------|
| `ReadUpdateActions` | `elasticache:DescribeUpdateActions` | unscoped read |
| `ApplyUpdatesToTaggedCaches` | `elasticache:BatchApplyUpdateAction` on replication groups and clusters | only resources tagged `managed-by=crossplane` |

Without it, the XR stays Ready and `status.maintenance.message` shows the AccessDenied.

On GCP the function reads a Memorystore for Redis instance (`gcp.redis` only, for its available
maintenance versions; the provider then sets the version): `redis.instances.get`, e.g.
`roles/redis.viewer` on the function's service account. Redis Cluster and Valkey need nothing:
the provider reports their versions.
