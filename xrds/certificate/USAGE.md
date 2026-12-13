# Certificate — Usage

## Shared fields

| Field | Required | Default | Description |
|-------|----------|---------|-------------|
| `spec.name` | yes | | Names the certificate (AWS: its `Name` tag; GCP: the certificate, and its DNS authorizations `<name>-<6 hex of the domain>`). Lowercase, digits and `-`, 3–63 characters. Immutable. |
| `spec.provider` | yes | | `aws` or `gcp`. Immutable. Needs the matching `spec.aws` / `spec.gcp` block (`spec.gcp` may be `{}`). |
| `spec.domainName` | yes | | Domain the certificate is for (`app.example.com`, `*.example.com`). AWS → `aws.domainName`; GCP → first of `gcp.domains`. Immutable: both clouds replace a certificate to change its domains. |
| `spec.subjectAlternativeNames` | no | `[]` | More domains on the same certificate. AWS → `aws.subjectAlternativeNames`; GCP → the rest of `gcp.domains`. Immutable. |
| `spec.validationMethod` | no | AWS none, GCP load balancer | `DNS` (both clouds: records in `dnsZone`), `EMAIL` (AWS only), `LOAD_BALANCER` (GCP only; no wildcards). A method the cloud doesn't have is rejected (`InvalidSpec`). AWS → `aws.validationMethod`; GCP → `gcp.validationMethod`. |
| `spec.dnsZone` | with DNS validation (unless you create the records) | — | Zone the validation records go in. AWS: Route53 hosted zone ID → `aws.zoneId`; GCP: Cloud DNS managed zone name → `gcp.managedZone`. Domains in other zones: `aws.zones` / `gcp.zones`. |
| `spec.tags` | no | `{}` | AWS tags / GCP labels on every taggable resource (AWS also gets `Name: <spec.name>`). The platform sets `managed-by`, `xr-namespace` and `xr-name`; setting them yourself is rejected. |
| `spec.deletionPolicy` | no | Guardrail default, else `Retain` | See [Deletion](#deletion). |
| `spec.writeConnectionSecretToRef.name` | no | `certificate-<metadata.name>` | Name of the Secret apps read. See [Connection Secret](#connection-secret). |

A field you set in the cloud block wins over the root field it maps from (e.g. `aws.domainName`).

## `spec.aws`

Every input of `terraform-aws-modules/acm/aws@6.3.1`, camelCased. Module defaults apply when a field is unset; a
Guardrail `defaults` or `locked` value takes precedence over them. These rules follow the module:

- One Route53 record per distinct domain, `*.` stripped (`example.com` and `*.example.com` share one), when
  `validationMethod: DNS`, `createRoute53Records` and `validateCertificate` (all default true). Each goes in
  `zones[<domain>]`, else `zoneId`. The records appear one reconcile after the certificate: their names come from
  ACM.
- A `CertificateValidation` when `validationMethod` is set, `validateCertificate` and `waitForValidation` (default
  true): it waits for the records (and `validationRecordFqdns`) and is Ready when ACM has issued the certificate,
  so the XR is Ready only then.
- No `validationMethod` (module default): just the certificate; right for a private certificate (`privateAuthorityArn`).

| Field | Type | Module default | Maps to |
|-------|------|----------------|---------|
| `region` | string, **required** | — | Certificate / CertificateValidation `region` (CloudFront needs `us-east-1`) |
| `domainName` | string | `spec.domainName` | Certificate `domainName` |
| `subjectAlternativeNames` | list | `spec.subjectAlternativeNames` | Certificate `subjectAlternativeNames` |
| `validationMethod` | `DNS` \| `EMAIL` | `spec.validationMethod` | Certificate `validationMethod` |
| `validationOption` | map of `{domainName?, validationDomain}` | `{}` | Certificate `validationOption` (EMAIL: where the mails go) |
| `keyAlgorithm` | string | ACM: `RSA_2048` | Certificate `keyAlgorithm` (`EC_prime256v1`, `EC_secp384r1`, `RSA_3072`, …) |
| `certificateTransparencyLoggingPreference` | bool | `true` | Certificate `options.certificateTransparencyLoggingPreference` `ENABLED`/`DISABLED` |
| `export` | `ENABLED` \| `DISABLED` | ACM: `DISABLED` | Certificate `options.export` (exportable certificates cost extra) |
| `privateAuthorityArn` | string | — | Certificate `certificateAuthorityArn` |
| `createRoute53Records` | bool | `true` | Route53 `Record`s created or not |
| `validateCertificate` | bool | `true` | records + validation created or not |
| `waitForValidation` | bool | `true` | `CertificateValidation` created or not |
| `zoneId` | string | `spec.dnsZone` | Record `zoneId` |
| `zones` | map domain → zone ID | `{}` | Record `zoneId` for that domain |
| `dnsTtl` | number | `60` | Record `ttl` |
| `validationAllowOverwriteRecords` | bool | `true` | Record `allowOverwrite` |
| `validationRecordFqdns` | list | `[]` | CertificateValidation `validationRecordFqdns` (records you manage) |

Not available: `create_certificate`, `create_route53_records_only`, `acm_certificate_domain_validation_options`,
`distinct_domain_names`, `putin_khuylo` (XR existence controls creation; the composition reads the validation
options from the certificate); `validation_timeout` (Terraform-only); `tags` (`spec.tags`).

## `spec.gcp`

No official module exists for Certificate Manager; these fields model the provider resources directly (see
[reference.yaml](reference.yaml)).

- With `validationMethod: DNS` (and no `issuanceConfig`): a `DnsAuthorization` per distinct domain (`*.` stripped)
  when `createDnsAuthorizations` (default true), and its CNAME `RecordSet` in `zones[<domain>]`, else `managedZone`,
  when `createDnsRecords` (default true). The certificate follows once every authorization exists.
- Without (`LOAD_BALANCER`, Google's default): no authorizations; Google validates through the load balancer serving
  the domains once the certificate is attached. Wildcards are rejected.
- `issuanceConfig`: a private certificate from CA Service; no authorization.
- The XR is Ready once the resources exist; the certificate may still be `PENDING_VALIDATION` (see `status`).

| Field | Type | Default | Maps to |
|-------|------|---------|---------|
| `location` | string | `global` | Certificate / DnsAuthorization `location` |
| `description` | string | — | Certificate `description` |
| `scope` | `DEFAULT` \| `EDGE_CACHE` \| `ALL_REGIONS` \| `CLIENT_AUTH` | Google: `DEFAULT` | Certificate `scope` |
| `domains` | list | `[spec.domainName, …spec.subjectAlternativeNames]` | Certificate `managed.domains` |
| `validationMethod` | `DNS` \| `LOAD_BALANCER` | `spec.validationMethod` | DnsAuthorizations or none |
| `createDnsAuthorizations` | bool | `true` | `DnsAuthorization`s created or not |
| `dnsAuthorizationType` | `FIXED_RECORD` \| `PER_PROJECT_RECORD` | Google: `FIXED_RECORD` | DnsAuthorization `type` |
| `dnsAuthorizations` | list of ids | — | Certificate `managed.dnsAuthorizations`, after the created ones |
| `issuanceConfig` | string | — | Certificate `managed.issuanceConfig` |
| `createDnsRecords` | bool | `true` | `RecordSet`s created or not |
| `managedZone` | string | `spec.dnsZone` | RecordSet `managedZone` |
| `zones` | map domain → zone | `{}` | RecordSet `managedZone` for that domain |
| `dnsTtl` | number | `60` | RecordSet `ttl` |

Not available: `selfManaged` (its private key would be in the spec), `project` (the provider's project, chart value
`gcp.project`), `labels` (`spec.tags`).

## Examples


### Minimal (AWS)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Certificate
metadata:
  name: web
  namespace: default
spec:
  name: example-web
  provider: aws
  domainName: app.example.com
  validationMethod: DNS
  dnsZone: Z0123456789ABCDEFGHIJ     # Route53 hosted zone for example.com
  aws:
    region: us-east-1
```

### Full (AWS)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Certificate
metadata:
  name: web
  namespace: default
spec:
  name: example-web
  provider: aws
  domainName: example.com
  subjectAlternativeNames:
  - '*.example.com'                  # same validation record as example.com
  - api.example.org                  # another zone: aws.zones
  validationMethod: DNS
  dnsZone: Z0123456789ABCDEFGHIJ
  tags:
    team: web
  deletionPolicy: Delete
  writeConnectionSecretToRef:
    name: web-certificate
  aws:
    region: us-east-1
    keyAlgorithm: EC_prime256v1
    certificateTransparencyLoggingPreference: true
    export: DISABLED
    dnsTtl: 300
    validationAllowOverwriteRecords: false
    zones:
      api.example.org: Z9876543210ZYXWVUTSRQ
    validationRecordFqdns:
    - _extra.example.com             # a record you manage elsewhere, also waited for
```

### Minimal (GCP)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Certificate
metadata:
  name: web
  namespace: default
spec:
  name: example-web
  provider: gcp
  domainName: app.example.com
  validationMethod: DNS
  dnsZone: example-com               # Cloud DNS managed zone for example.com
  gcp: {}
```

### Full (GCP)

```yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Certificate
metadata:
  name: web
  namespace: default
spec:
  name: example-web
  provider: gcp
  domainName: example.com
  subjectAlternativeNames:
  - '*.example.com'
  - api.example.org
  validationMethod: DNS
  dnsZone: example-com
  tags:
    team: web
  deletionPolicy: Delete
  gcp:
    location: global
    description: Web frontends
    scope: DEFAULT
    dnsAuthorizationType: FIXED_RECORD
    dnsTtl: 300
    zones:
      api.example.org: example-org
    dnsAuthorizations:
    - projects/my-project/locations/global/dnsAuthorizations/shared-example-net
```

### Baseline Guardrail

The suggested [examples/guardrail-baseline.yaml](examples/guardrail-baseline.yaml):

```yaml
# Suggested baseline for Certificate. A starting point for the platform team; not installed by the chart.
apiVersion: platform.zcentric.com/v1alpha1
kind: Guardrail
metadata:
  name: certificate-baseline
spec:
  target:
    kind: Certificate
  locked:
    # ownership proven by DNS records the platform can see and audit, renewed automatically (no email loops)
    validationMethod: DNS
    aws:
      # certificates show up in public CT logs, so mis-issuance for your domains can be detected
      certificateTransparencyLoggingPreference: true
      # the private key never leaves ACM
      export: DISABLED
  defaults:
    aws:
      # ECDSA P-256: smaller and faster than RSA_2048 (the ACM default); set RSA_2048 for very old clients
      keyAlgorithm: EC_prime256v1
  forbidden:
    # keys below 2048-bit RSA
    aws.keyAlgorithm: [RSA_1024]
  deletionPolicy:
    allowed: [Retain, Delete]
    default: Retain
  exceptions: []
```

With it, a certificate that sets nothing more is validated by DNS, logged to certificate transparency logs, not
exportable, gets an ECDSA P-256 key on AWS, and `Retain`. These are rejected:

```yaml
spec:
  validationMethod: EMAIL
# GuardrailViolation: spec.validationMethod is locked to 'DNS' by Guardrail certificate-baseline (got 'EMAIL')
---
spec:
  aws:
    region: us-east-1
    export: ENABLED
# GuardrailViolation: spec.aws.export is locked to 'DISABLED' by Guardrail certificate-baseline (got 'ENABLED')
---
spec:
  aws:
    region: us-east-1
    keyAlgorithm: RSA_1024
# GuardrailViolation: spec.aws.keyAlgorithm value 'RSA_1024' is forbidden by Guardrail certificate-baseline
---
spec:
  deletionPolicy: Force
# GuardrailViolation: spec.deletionPolicy 'Force' is not allowed by Guardrail certificate-baseline (allowed: Delete, Retain)
```

### In a Helm chart

```yaml
# templates/certificate.yaml
apiVersion: platform.zcentric.com/v1alpha1
kind: Certificate
metadata:
  name: {{ .Release.Name }}
spec:
  name: {{ .Release.Name }}-{{ .Release.Namespace }}
  provider: {{ .Values.certificate.provider | default "aws" }}
  domainName: {{ .Values.certificate.domainName }}
  validationMethod: DNS
  dnsZone: {{ .Values.certificate.dnsZone }}
  {{- with .Values.certificate.aws }}
  aws: {{- toYaml . | nindent 4 }}
  {{- end }}
  {{- with .Values.certificate.gcp }}
  gcp: {{- toYaml . | nindent 4 }}
  {{- end }}
---
# e.g. an AWS Load Balancer Controller Ingress, reading the ARN from the Secret through your tooling, or:
#   alb.ingress.kubernetes.io/certificate-arn: <status.certificateId>
```

## Connection Secret

`certificate-<metadata.name>` (or `spec.writeConnectionSecretToRef.name`), written once the certificate exists (on
AWS possibly before it is issued: wait for the XR to be Ready). It names the certificate; it holds no private key and
no credentials.

| Key | AWS | GCP |
|-----|-----|-----|
| `CERTIFICATE_ID` | certificate ARN | `projects/<p>/locations/<l>/certificates/<name>` |
| `CERTIFICATE_DOMAIN` | `aws.domainName` | first of `gcp.domains` |
| `CERTIFICATE_ARN`, `CERTIFICATE_REGION` | yes | — |
| `CERTIFICATE_LOCATION` | — | yes |

## Deletion

| `deletionPolicy` | While it exists | When the XR is deleted |
|------------------|-----------------|------------------------|
| `Delete` | — (certificates have no deletion protection) | deleted with its validation records and authorizations; ACM refuses while a load balancer still uses the certificate (`ResourceInUseException`) and Crossplane retries |
| `Retain` (default) | — | **left in the cloud** (certificate, records, authorizations); ACM keeps renewing it while the records stay |
| `Force` | — | same as `Delete` (nothing to bypass) |

To delete a `Retain` certificate: set `deletionPolicy: Delete`, wait until the XR is `SYNCED=True`, then delete
the XR. With Helm: `helm upgrade` with the new value, then `helm uninstall`. Detach it from load balancers first.
The suggested baseline forbids `Force`.

## Status

| Field | Description |
|-------|-------------|
| `status.message` | Human-readable state / error |
| `status.certificateId` | AWS ARN / GCP certificate id |
| `status.certificateStatus` | `PENDING_VALIDATION`, `ISSUED`, `FAILED` (GCP `PROVISIONING` / `ACTIVE` mapped), or another ACM status (`INACTIVE`, `EXPIRED`, `REVOKED`, `VALIDATION_TIMED_OUT`) |
| `status.validationRecords[]` | `{domain, name, type, value}`: the DNS records proving ownership (create them yourself when record creation is off) |
| `status.aws.acmCertificateArn`, `acmCertificateStatus`, `acmCertificateDomainValidationOptions`, `acmCertificateValidationEmails`, `validationRoute53RecordFqdns`, `distinctDomainNames`, `validationDomains` | Module outputs |
| `status.gcp.id`, `state`, `sanDnsnames`, `authorizationAttemptInfo`, `provisioningIssue`, `dnsAuthorizations[]` (`{domain, id, record}`) | Certificate Manager outputs |
| `status.guardrails` | Guardrails applied and exceptions used |
