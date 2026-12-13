"""Render tests for Certificate on AWS (ACM + Route53) and GCP (Certificate Manager + Cloud DNS; render only).
Guardrail engine itself: tests/core."""
import base64
from pathlib import Path

import yaml

from harness import fatal, run

CERT = 'registry.xrds.certificate.Certificate'
EX = Path('xrds/certificate/examples')
NS = {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': 'default'}}
SETTINGS = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'xrd-registry-settings', 'namespace': 'crossplane-system'},
            'data': {'gcpProject': 'proj-1'}}
CLUSTER = [NS, SETTINGS]
ARN = 'arn:aws:acm:us-east-1:111122223333:certificate/abcd'
ZONE = 'Z0123456789ABCDEFGHIJ'
RETAIN = ['Observe', 'Create', 'Update', 'LateInitialize']


def example(name):
    return yaml.safe_load((EX / f'{name}.yaml').read_text())


def xr(cloud=None, ex='minimal', **spec):
    x = example(ex)
    x['spec'].update(spec)
    p = x['spec']['provider']
    x['spec'][p] = {**x['spec'].get(p, {}), **(cloud or {})}
    return x


def gxr(gcp=None, **spec):
    return xr(gcp, ex='gcp-minimal', **spec)


def _at(obj, state):
    fp, kind = obj['spec']['forProvider'], obj['kind']
    if kind == 'Certificate' and obj['apiVersion'].startswith('acm.'):
        names = [fp['domainName'], *fp.get('subjectAlternativeNames', [])]
        return {'arn': ARN, 'status': state, 'domainValidationOptions': [
            {'domainName': d, 'resourceRecordName': f'_x.{d.replace("*.", "")}.', 'resourceRecordType': 'CNAME',
             'resourceRecordValue': f'_y.{d.replace("*.", "")}.acm-validations.aws.'} for d in names]}
    if kind == 'Record':
        return {'fqdn': fp['name'].rstrip('.'), 'id': 'r'}
    if kind == 'DnsAuthorization':
        ext = obj['metadata']['annotations']['crossplane.io/external-name']
        return {'id': f'projects/proj-1/locations/global/dnsAuthorizations/{ext}', 'dnsResourceRecord': [
            {'name': f'_acme-challenge.{fp["domain"]}.', 'type': 'CNAME', 'data': f'{ext}.authorize.certificatemanager.goog.'}]}
    if kind == 'Certificate':
        ext = obj['metadata']['annotations']['crossplane.io/external-name']
        return {'id': f'projects/proj-1/locations/global/certificates/{ext}', 'managed': {'state': 'PROVISIONING'}}
    return {'id': 'x'}


def live(out, state='PENDING_VALIDATION'):
    """Observed state after everything from `out` was created."""
    return {k: {**v, 'status': {'atProvider': _at(v, state)}} for k, v in out['resources'].items() if 'spec' in v}


def render(x, cluster=CLUSTER, rounds=4, state='PENDING_VALIDATION'):
    """Render like successive reconciles: each round observes what the previous one desired."""
    out = run(x, CERT, cluster=cluster)
    for _ in range(rounds - 1):
        if fatal(out):
            break
        out = run(x, CERT, observed=live(out, state), cluster=cluster)
    return out


def fp(out, key):
    return out['resources'][key]['spec']['forProvider']


def ok(out):
    assert not fatal(out), fatal(out)
    return out


def secret(out):
    return {k: base64.b64decode(v).decode() for k, v in out['resources']['connection-secret']['data'].items()}


# ---- AWS ---------------------------------------------------------------------------------

def test_aws_minimal_certificate_then_record_then_validation():
    first = ok(run(example('minimal'), CERT, cluster=CLUSTER))
    assert set(first['resources']) == {'certificate'}
    out = ok(render(example('minimal')))
    assert set(out['resources']) == {'certificate', 'validation-app.example.com', 'validation', 'connection-secret'}
    c = out['resources']['certificate']
    assert (c['apiVersion'], c['kind']) == ('acm.aws.m.upbound.io/v1beta1', 'Certificate')
    assert fp(out, 'certificate') == {
        'region': 'us-east-1', 'domainName': 'app.example.com', 'validationMethod': 'DNS',
        'options': {'certificateTransparencyLoggingPreference': 'ENABLED'},
        'tags': {'Name': 'example-web', 'managed-by': 'crossplane', 'xr-namespace': 'default', 'xr-name': 'web'}}
    rec = out['resources']['validation-app.example.com']
    assert (rec['apiVersion'], rec['kind']) == ('route53.aws.m.upbound.io/v1beta1', 'Record')
    assert rec['spec']['forProvider'] == {'zoneId': ZONE, 'name': '_x.app.example.com.', 'type': 'CNAME', 'ttl': 60,
                                          'records': ['_y.app.example.com.acm-validations.aws.'], 'allowOverwrite': True}
    assert fp(out, 'validation') == {'region': 'us-east-1', 'certificateArn': ARN,
                                     'validationRecordFqdns': ['_x.app.example.com']}
    st = out['xr']['status']
    assert st['certificateId'] == ARN and st['certificateStatus'] == 'PENDING_VALIDATION'
    assert st['validationRecords'] == [{'domain': 'app.example.com', 'name': '_x.app.example.com.', 'type': 'CNAME',
                                        'value': '_y.app.example.com.acm-validations.aws.'}]
    assert st['aws']['acmCertificateArn'] == ARN and st['aws']['distinctDomainNames'] == ['app.example.com']
    assert secret(out) == {'CERTIFICATE_ID': ARN, 'CERTIFICATE_ARN': ARN, 'CERTIFICATE_DOMAIN': 'app.example.com',
                           'CERTIFICATE_REGION': 'us-east-1'}
    assert out['resources']['connection-secret']['metadata']['name'] == 'certificate-web'


def test_aws_issued_status():
    assert ok(render(example('minimal'), state='ISSUED'))['xr']['status']['certificateStatus'] == 'ISSUED'


def test_aws_full_example():
    out = ok(render(example('full')))
    c = fp(out, 'certificate')
    assert c['subjectAlternativeNames'] == ['*.example.com', 'api.example.org'] and c['keyAlgorithm'] == 'EC_prime256v1'
    assert c['options'] == {'certificateTransparencyLoggingPreference': 'ENABLED', 'export': 'DISABLED'}
    assert c['tags']['team'] == 'web'
    # *.example.com shares example.com's record (the module strips "*." and keeps distinct records)
    assert {k for k in out['resources'] if k.startswith('validation-')} == {'validation-example.com', 'validation-api.example.org'}
    assert fp(out, 'validation-api.example.org')['zoneId'] == 'Z9876543210ZYXWVUTSRQ'
    assert fp(out, 'validation-example.com')['zoneId'] == ZONE
    assert fp(out, 'validation-example.com')['ttl'] == 300 and fp(out, 'validation-example.com')['allowOverwrite'] is False
    assert fp(out, 'validation')['validationRecordFqdns'] == ['_x.example.com', '_x.api.example.org', '_extra.example.com']
    assert out['resources']['connection-secret']['metadata']['name'] == 'web-certificate'


def test_aws_dns_validation_needs_a_zone():
    x = xr()
    del x['spec']['dnsZone']
    assert 'no Route53 zone' in fatal(render(x))[0]
    # records left to the consumer: no zone needed, validation waits for the FQDNs they name
    out = ok(render(x | {'spec': {**x['spec'], 'aws': {'region': 'us-east-1', 'createRoute53Records': False,
                                                         'validationRecordFqdns': ['_x.app.example.com']}}}))
    assert not [k for k in out['resources'] if k.startswith('validation-')]
    assert fp(out, 'validation')['validationRecordFqdns'] == ['_x.app.example.com']
    assert out['xr']['status']['validationRecords'][0]['name'] == '_x.app.example.com.'  # what to create


def test_aws_no_validation_or_wait():
    out = ok(render(xr({'waitForValidation': False})))
    assert 'validation' not in out['resources'] and 'validation-app.example.com' in out['resources']
    out = ok(render(xr({'validateCertificate': False})))
    assert set(out['resources']) == {'certificate', 'connection-secret'}


def test_aws_email_validation_and_private_ca():
    out = ok(render(xr({'validationOption': {'app.example.com': {'validationDomain': 'example.com'}}},
                       validationMethod='EMAIL')))
    assert fp(out, 'certificate')['validationOption'] == [{'domainName': 'app.example.com', 'validationDomain': 'example.com'}]
    assert set(out['resources']) == {'certificate', 'validation', 'connection-secret'}
    assert 'validationRecordFqdns' not in fp(out, 'validation')
    x = xr({'privateAuthorityArn': 'arn:aws:acm-pca:us-east-1:111122223333:certificate-authority/ca'})
    del x['spec']['validationMethod']
    out = ok(render(x))
    assert fp(out, 'certificate')['certificateAuthorityArn'].endswith(':certificate-authority/ca')
    assert set(out['resources']) == {'certificate', 'connection-secret'}  # module: no validation without a method
    assert 'aws validates by DNS or EMAIL' in fatal(render(xr(validationMethod='LOAD_BALANCER')))[0]


def test_aws_cloud_field_wins_over_root():
    out = ok(render(xr({'domainName': 'other.example.com'})))
    assert fp(out, 'certificate')['domainName'] == 'other.example.com'


def test_baseline_guardrail_defaults_and_locks():
    g = example('guardrail-baseline')
    out = ok(render(xr(), cluster=CLUSTER + [g]))
    c = fp(out, 'certificate')
    assert c['options'] == {'certificateTransparencyLoggingPreference': 'ENABLED', 'export': 'DISABLED'}
    assert c['keyAlgorithm'] == 'EC_prime256v1'
    assert out['resources']['certificate']['spec']['managementPolicies'] == RETAIN
    assert out['xr']['status']['guardrails']['applied'] == ['certificate-baseline']
    assert 'export' in fatal(render(xr({'export': 'ENABLED'}), cluster=CLUSTER + [g]))[0]
    assert 'certificateTransparencyLoggingPreference' in fatal(
        render(xr({'certificateTransparencyLoggingPreference': False}), cluster=CLUSTER + [g]))[0]
    assert 'validationMethod' in fatal(render(xr(validationMethod='EMAIL'), cluster=CLUSTER + [g]))[0]
    assert 'RSA_1024' in fatal(render(xr({'keyAlgorithm': 'RSA_1024'}), cluster=CLUSTER + [g]))[0]
    assert fatal(render(xr(deletionPolicy='Force'), cluster=CLUSTER + [g]))
    # unset validationMethod: the lock fills it in, so the records are made
    x = xr()
    del x['spec']['validationMethod']
    assert 'validation-app.example.com' in ok(render(x, cluster=CLUSTER + [g]))['resources']


def test_deletion_policies():
    retain = render(xr())['resources']
    for key in ('certificate', 'validation-app.example.com', 'validation'):
        assert retain[key]['spec']['managementPolicies'] == RETAIN
    for policy in ('Delete', 'Force'):
        assert render(xr(deletionPolicy=policy))['resources']['certificate']['spec']['managementPolicies'] == ['*']


def test_org_tags_win_and_reserved_rejected():
    out = ok(render(xr(tags={'team': 'a'})))
    assert fp(out, 'certificate')['tags'] == {'Name': 'example-web', 'team': 'a', 'managed-by': 'crossplane',
                                              'xr-namespace': 'default', 'xr-name': 'web'}
    assert fatal(render(xr(tags={'managed-by': 'me'})))


def test_live_certificate_keeps_records_and_validation_when_outputs_briefly_missing():
    x = xr()
    out = ok(render(x))
    obs = live(out)
    obs['certificate']['status']['atProvider'] = {}
    obs['validation-app.example.com']['status']['atProvider'] = {}
    x['status'] = out['xr']['status']
    again = ok(run(x, CERT, observed=obs, cluster=CLUSTER))
    assert {'validation-app.example.com', 'validation'} <= set(again['resources'])
    assert fp(again, 'validation') == fp(out, 'validation')


# ---- GCP ---------------------------------------------------------------------------------

def test_gcp_minimal_authorization_then_record_and_certificate():
    first = ok(run(example('gcp-minimal'), CERT, cluster=CLUSTER))
    assert set(first['resources']) == {'dns-authorization-app.example.com'}  # the certificate waits for its id
    out = ok(render(example('gcp-minimal')))
    assert set(out['resources']) == {'dns-authorization-app.example.com', 'validation-app.example.com', 'certificate',
                                     'connection-secret'}
    a = out['resources']['dns-authorization-app.example.com']
    assert (a['apiVersion'], a['kind']) == ('certificatemanager.gcp.m.upbound.io/v1beta1', 'DnsAuthorization')
    ext = a['metadata']['annotations']['crossplane.io/external-name']
    assert ext.startswith('example-web-') and len(ext) == len('example-web-') + 6
    assert fp(out, 'dns-authorization-app.example.com') == {
        'project': 'proj-1', 'location': 'global', 'domain': 'app.example.com',
        'labels': {'managed-by': 'crossplane', 'xr-namespace': 'default', 'xr-name': 'web'}}
    rec = out['resources']['validation-app.example.com']
    assert (rec['apiVersion'], rec['kind']) == ('dns.gcp.m.upbound.io/v1beta1', 'RecordSet')
    assert rec['spec']['forProvider'] == {'project': 'proj-1', 'managedZone': 'example-com',
                                          'name': '_acme-challenge.app.example.com.', 'type': 'CNAME', 'ttl': 60,
                                          'rrdatas': [f'{ext}.authorize.certificatemanager.goog.']}
    c = out['resources']['certificate']
    assert c['metadata']['annotations']['crossplane.io/external-name'] == 'example-web'
    assert fp(out, 'certificate')['managed'] == {
        'domains': ['app.example.com'], 'dnsAuthorizations': [f'projects/proj-1/locations/global/dnsAuthorizations/{ext}']}
    st = out['xr']['status']
    cid = 'projects/proj-1/locations/global/certificates/example-web'
    assert st['certificateId'] == cid and st['certificateStatus'] == 'PENDING_VALIDATION'
    assert st['gcp']['state'] == 'PROVISIONING'
    assert st['validationRecords'][0]['name'] == '_acme-challenge.app.example.com.'
    assert secret(out) == {'CERTIFICATE_ID': cid, 'CERTIFICATE_DOMAIN': 'app.example.com', 'CERTIFICATE_LOCATION': 'global'}


def test_gcp_full_example():
    out = ok(render(example('gcp-full')))
    auths = sorted(k for k in out['resources'] if k.startswith('dns-authorization-'))
    assert auths == ['dns-authorization-api.example.org', 'dns-authorization-example.com']  # wildcard shares example.com's
    assert fp(out, 'validation-api.example.org')['managedZone'] == 'example-org'
    assert fp(out, 'validation-example.com')['managedZone'] == 'example-com' and fp(out, 'validation-example.com')['ttl'] == 300
    c = fp(out, 'certificate')
    assert c['managed']['domains'] == ['example.com', '*.example.com', 'api.example.org']
    assert len(c['managed']['dnsAuthorizations']) == 3
    assert c['managed']['dnsAuthorizations'][-1].endswith('/shared-example-net')
    assert c['scope'] == 'DEFAULT' and c['description'] == 'Web frontends' and c['labels']['team'] == 'web'
    assert fp(out, 'dns-authorization-example.com')['type'] == 'FIXED_RECORD'


def test_gcp_load_balancer_and_private():
    x = gxr(validationMethod='LOAD_BALANCER')
    out = ok(render(x))
    assert set(out['resources']) == {'certificate', 'connection-secret'}
    assert 'dnsAuthorizations' not in fp(out, 'certificate')['managed']
    assert 'wildcard' in fatal(render(gxr(validationMethod='LOAD_BALANCER', subjectAlternativeNames=['*.example.com'])))[0]
    assert 'gcp validates by DNS or LOAD_BALANCER' in fatal(render(gxr(validationMethod='EMAIL')))[0]
    out = ok(render(gxr({'issuanceConfig': 'projects/proj-1/locations/global/certificateIssuanceConfigs/ca'})))
    assert set(out['resources']) == {'certificate', 'connection-secret'}


def test_gcp_dns_validation_needs_a_zone():
    x = gxr()
    del x['spec']['dnsZone']
    assert 'no Cloud DNS zone' in fatal(render(x))[0]
    out = ok(render(gxr({'createDnsRecords': False}, dnsZone=None)))
    assert 'validation-app.example.com' not in out['resources'] and 'certificate' in out['resources']


def test_gcp_baseline_locks_dns_validation():
    g = example('guardrail-baseline')
    x = gxr()
    del x['spec']['validationMethod']
    assert 'dns-authorization-app.example.com' in ok(render(x, cluster=CLUSTER + [g]))['resources']
    assert 'validationMethod' in fatal(render(gxr(validationMethod='LOAD_BALANCER'), cluster=CLUSTER + [g]))[0]
    out = ok(render(gxr(), cluster=CLUSTER + [g]))
    assert out['resources']['certificate']['spec']['managementPolicies'] == RETAIN
