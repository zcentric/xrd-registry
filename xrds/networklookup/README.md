# NetworkLookup

A read-only lookup of an existing network. It finds exactly one VPC (AWS) or VPC network
(GCP) and publishes what other XRDs, and people, need about it. The output names follow the
popular Terraform network module of each cloud: `terraform-aws-modules/vpc` (VPC id and CIDR,
subnets by tier, route tables, NAT and internet gateways, subnet groups) and
`terraform-google-modules/network` (network id and self link, subnets). It creates nothing.

A `Cache` (and later databases, clusters and so on) takes the VPC and subnets from it with
`networkRef: { name: <lookup> }`. You declare the network once per namespace instead of
copying subnet ids into every XR.

## Minimal example

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: NetworkLookup
metadata: { name: main, namespace: my-team }
spec:
  provider: aws
  aws:
    region: us-east-1
    vpcTags: { Name: main }
```

```bash
kubectl get networklookups.platform.zcentric.com -n my-team
# NAME   VPC                     FOUND   MESSAGE
# main   vpc-0a1b2c3d4e5f60718   true    Found vpc-0a1b2c3d4e5f60718
```

## How it finds the network (AWS)

- `vpcId` and/or `vpcTags` (all tags must match) select the VPC. **Exactly one** VPC must
  match. Zero or several leave it not ready, and the message says how many matched; it never
  picks one.
- Subnets are sorted into tiers by their `Name` tag, `<name>-<suffix>-<az>`, which is how
  `terraform-aws-modules/vpc` names them. The suffixes default to that module's
  (`public`, `private`, `db`, `elasticache`, `intra`, `redshift`, `outpost`); change them
  with `subnetSuffixes`.
- It queries AWS from the composition function at most every 300 s for an unchanged spec.
  A spec change queries again straight away. If AWS errors, it keeps the last good result.

## How it finds the network (GCP)

```yaml
spec:
  provider: gcp
  gcp:
    name: main                # the network's name
    project: net-host-proj    # optional (Shared VPC host); default: registry setting gcpProject
```

- By name, in one project. Compute networks carry no labels to filter on, so a name is the
  only selector; a missing network leaves it not ready.
- It lists the network's subnets in every region, through the Compute REST API, from the
  function, with the same 300 s rate limit and keep-last-good-result behaviour.

## What gets created

Nothing. It is a data source.

## Guardrails

None suggested. A Guardrail could pin `aws.region`, require `vpcTags`, or pin `gcp.project`.

## Dependencies

None. The function needs read access to the cloud; see [IAM.md](IAM.md).

See [USAGE.md](USAGE.md), [IAM.md](IAM.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
