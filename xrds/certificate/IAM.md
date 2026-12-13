# Certificate — IAM

## AWS

Crossplane acts in the AWS account it runs in via `ClusterProviderConfig/default`
(IRSA / EKS Pod Identity on the provider pods).

## Provider policy: [iam/provider-policy.json](iam/provider-policy.json)

Changes and deletes only certificates tagged `managed-by=crossplane` (AGENTS.md "Provider IAM"). ACM
evaluates `aws:RequestTag` on `RequestCertificate`/`AddTagsToCertificate` and `aws:ResourceTag` on the
certificate actions. Route53 records can't be tagged, and Route53 has no tag condition on
`ChangeResourceRecordSets`: record changes are scoped by what they change instead.

| Statement | Allows | Scoped by |
|-----------|--------|-----------|
| `Read` | `acm:DescribeCertificate`, `GetCertificate`, `ListCertificates`, `ListTagsForCertificate`; `route53:GetChange`, `GetHostedZone`, `ListResourceRecordSets` | — (reads only) |
| `CertificateCreateOnlyTagged` | `acm:RequestCertificate`, `acm:AddTagsToCertificate` | request carries `managed-by=crossplane` |
| `CertificateManageOnlyTagged` | `acm:UpdateCertificateOptions` (transparency logging, export), `DeleteCertificate`, `AddTagsToCertificate`, `RemoveTagsFromCertificate` | certificate's `managed-by=crossplane` tag |
| `Route53ValidationRecords` | `route53:ChangeResourceRecordSets` in any hosted zone | **not by tag**: only `CNAME` records whose name starts with `_` (`route53:ChangeResourceRecordSetsRecordTypes`, `…NormalizedRecordNames`), which is the shape of ACM validation records |
| `KeepManagedByTag` (Deny) | removing the `managed-by` tag | — |
| `NoOtherManagedByValue` (Deny) | requesting or tagging with `managed-by` other than `crossplane` | — |
| `NoClaimingOthers` (Deny) | tagging a certificate whose `managed-by` is another value | — |

### Limits

- `Route53ValidationRecords` lets the provider create, change or delete **any** `_…` CNAME in **any**
  hosted zone of the account, including validation records of certificates it doesn't manage
  (`allowOverwrite`, the module default, upserts over them). Narrow `Resource` to the hosted zones apps
  may use (`arn:aws:route53:::hostedzone/Z0123…`) when you deploy the policy.
- Like S3 and ElastiCache, a certificate with **no** `managed-by` tag can be claimed: `AddTagsToCertificate`
  with `managed-by=crossplane` passes `CertificateCreateOnlyTagged`. An SCP that denies
  `acm:AddTagsToCertificate` with `aws:RequestTag/managed-by` to every principal but Crossplane's closes that.
- Private certificates (`aws.privateAuthorityArn`): ACM Private CA must let the provider's role issue from the
  CA (`acm-pca:IssueCertificate` in the CA's account or a CA resource policy). Not granted here: which CA apps may
  use is the platform's call.
- No KMS or `iam:PassRole` is needed.

## GCP

Crossplane works in the GCP project of `ClusterProviderConfig/default`. Give its service account, in
that project:

| Role | For |
|------|-----|
| `roles/certificatemanager.editor` | certificates and DNS authorizations |
| `roles/dns.admin` on the managed zones the records go in (or the project) | the authorization CNAME records |
| `roles/privateca.certificateRequester` on the CA pool | only for private certificates (`gcp.issuanceConfig`) |

### Limits

- **No equivalent of the AWS `managed-by` scoping.** GCP IAM conditions can match resource names
  and Resource Manager *tags*, not *labels*. To limit what the provider can touch, give Crossplane
  its own project, or grant `roles/dns.admin` only on the zones apps may use.
- Not checked against real GCP: there is no GCP emulator. GCP is covered by render tests only.

## Apps

The connection Secret holds no credentials and no private key. Whoever attaches the certificate needs
its own permission: AWS `acm:DescribeCertificate` and the load balancer / CloudFront actions; GCP
`certificatemanager.certs.use` (in `roles/certificatemanager.editor` / `owner`) for a certificate map entry.

## Function permissions

None: the function makes no cloud calls for Certificate.
