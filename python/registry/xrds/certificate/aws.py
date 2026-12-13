"""AWS rendering for Certificate. Mirrors terraform-aws-modules/acm/aws 6.3.1 main.tf, resource by resource:
an ACM certificate, a Route53 validation record per distinct domain, and a CertificateValidation that is Ready
once ACM has issued the certificate.

c.cloud_spec already has Guardrail defaults/locks and the root fields applied. managementPolicies and
providerConfigRef are applied by RegistryComposite afterwards.
"""
from registry.core.base import plain
from registry.xrds.topic.gcp import _clean

ACM = 'acm.aws.m.upbound.io/v1beta1'
ROUTE53 = 'route53.aws.m.upbound.io/v1beta1'

# Module variable defaults (camelCased). Never in the schema: Guardrails must see unset as unset.
MODULE_DEFAULTS = {'certificateTransparencyLoggingPreference': True, 'createRoute53Records': True, 'dnsTtl': 60,
                   'domainName': '', 'subjectAlternativeNames': [], 'validateCertificate': True,
                   'validationAllowOverwriteRecords': True, 'validationOption': {}, 'validationRecordFqdns': [],
                   'waitForValidation': True, 'zoneId': '', 'zones': {}}


def strip(domain: str) -> str:
    return domain.replace('*.', '')


def validation_domains(options) -> list[dict]:
    """local.validation_domains: the certificate's domain validation options, "*." stripped, distinct, in order."""
    out = []
    for o in options or []:
        o = {**o, 'domainName': strip(o['domainName'])}
        if o not in out:
            out.append(o)
    return out


def records(domains) -> list[dict]:
    return [{'domain': o['domainName'], 'name': o.get('resourceRecordName'), 'type': o.get('resourceRecordType'),
             'value': o.get('resourceRecordValue')} for o in domains if o.get('resourceRecordName')]


def compose(c):
    s = {**MODULE_DEFAULTS, **{k: v for k, v in c.cloud_spec.items() if v is not None}}
    region, method = s['region'], s.get('validationMethod')
    sans = s['subjectAlternativeNames']
    distinct = list(dict.fromkeys(strip(d) for d in [s['domainName'], *sans]))
    with_records = method == 'DNS' and s['createRoute53Records'] and s['validateCertificate']
    if with_records and (missing := [d for d in distinct if not s['zones'].get(d, s['zoneId'])]):
        raise ValueError(f'spec.dnsZone (aws.zoneId) or aws.zones: no Route53 zone for the validation record of '
                         f'{", ".join(missing)} (or set aws.createRoute53Records: false and create the records yourself)')

    cert = c.resources['certificate']('Certificate', ACM)
    cert.spec.forProvider = _clean({
        'region': region, 'domainName': s['domainName'], 'subjectAlternativeNames': sans or None,
        'validationMethod': method, 'keyAlgorithm': s.get('keyAlgorithm'),
        'certificateAuthorityArn': s.get('privateAuthorityArn'),
        'options': {'certificateTransparencyLoggingPreference':
                    'ENABLED' if s['certificateTransparencyLoggingPreference'] else 'DISABLED', 'export': s.get('export')},
        'validationOption': [{'domainName': v.get('domainName', k), 'validationDomain': v['validationDomain']}
                             for k, v in s['validationOption'].items()] or None,
        'tags': {'Name': c.effective['name'], **c.tags}})
    obs = plain(cert.observed.status.atProvider) or {}
    last = c.observed_status.get('aws') or {}  # a live certificate's outputs, should the provider briefly not report them
    arn = obs.get('arn') or last.get('acmCertificateArn')
    domains = validation_domains(obs.get('domainValidationOptions') or last.get('acmCertificateDomainValidationOptions'))

    # The records come from the certificate's domain validation options: they follow once it exists.
    fqdns = []
    for o in domains if with_records else []:
        r = c.resources[f'validation-{o["domainName"]}']('Record', ROUTE53)
        r.spec.forProvider = {'zoneId': s['zones'].get(o['domainName'], s['zoneId']), 'name': o['resourceRecordName'],
                              'type': o['resourceRecordType'], 'ttl': s['dnsTtl'], 'records': [o['resourceRecordValue']],
                              'allowOverwrite': s['validationAllowOverwriteRecords']}
        fqdns.append((plain(r.observed.status.atProvider) or {}).get('fqdn'))
    if not (domains and all(fqdns)):  # validationRecordFqdns can't change later: wait for every record
        fqdns = last.get('validationRoute53RecordFqdns') or ([] if not with_records else None)

    if method and s['validateCertificate'] and s['waitForValidation'] and arn and fqdns is not None:
        v = c.resources['validation']('CertificateValidation', ACM)
        v.spec.forProvider = _clean({'region': region, 'certificateArn': arn,
                                     'validationRecordFqdns': [*fqdns, *s['validationRecordFqdns']] or None})

    status = obs.get('status') or last.get('acmCertificateStatus')
    outputs = {'acmCertificateArn': arn, 'acmCertificateStatus': status,
               'acmCertificateDomainValidationOptions': obs.get('domainValidationOptions')
               or last.get('acmCertificateDomainValidationOptions'),
               'acmCertificateValidationEmails': obs.get('validationEmails'),
               'validationRoute53RecordFqdns': fqdns or None, 'distinctDomainNames': distinct,
               'validationDomains': domains or None}
    for k, v in outputs.items():
        if v:
            c.status.aws[k] = v
    if arn:
        c.status.certificateId = arn
    if status:
        c.status.certificateStatus = status
    if recs := records(domains):
        c.status.validationRecords = recs

    # the app-facing connection Secret: what to point a load balancer / CloudFront at. No private key: ACM keeps it.
    c.publish_connection({'CERTIFICATE_ID': arn, 'CERTIFICATE_ARN': arn, 'CERTIFICATE_DOMAIN': s['domainName'],
                          'CERTIFICATE_REGION': region}, required=('CERTIFICATE_ID',))
