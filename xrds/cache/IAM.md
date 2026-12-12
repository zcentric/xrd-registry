# Cache — IAM

Crossplane works in the AWS account it runs in, through `ClusterProviderConfig/default`
(IRSA or EKS Pod Identity on the provider pods). A Cache needs no function permissions of its
own. The `NetworkLookup` it references does; see
[networklookup/IAM.md](../networklookup/IAM.md).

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
- `kmsKeyArn`: the key policy must allow the provider role `kms:CreateGrant` and
  `kms:DescribeKey`. Grant those in the key policy, scoped to that key.
- Not checked against real AWS: aws-emulator does not evaluate IAM. `make iam-check` checks
  every action, resource and condition key against AWS's IAM reference
  (`hack/iamcheck.py`). e2e checks that the replication group, subnet group and security
  group carry the tag.

## Function permissions

None for Cache itself.
