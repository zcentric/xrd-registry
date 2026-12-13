"""Certificate (aws) on OrbStack k8s + aws-emulator. Run: make up install && make e2e XRD=certificate

aws-emulator can't resolve public DNS, so issuance isn't asserted: tests set waitForValidation false (no
CertificateValidation) and check the certificate, its tags and the Route53 validation record."""
import json
import subprocess
import uuid
from pathlib import Path

import pytest
import yaml
from botocore.exceptions import ClientError

from conftest import K, apply, condition, get, kubectl, secret_data, wait_for

pytestmark = pytest.mark.e2e
EX = Path('xrds/certificate/examples')
XR = 'certificate.platform.zcentric.com'


@pytest.fixture(scope='module')
def acm(aws):
    return aws('acm')


@pytest.fixture
def zone(aws, namespace):
    """A Route53 hosted zone of its own per test: (zone id, domain)."""
    r53 = aws('route53')
    domain = f'{namespace}.example.com'
    zid = r53.create_hosted_zone(Name=domain, CallerReference=str(uuid.uuid4()))['HostedZone']['Id'].split('/')[-1]
    yield zid, domain
    for rs in r53.list_resource_record_sets(HostedZoneId=zid)['ResourceRecordSets']:
        if rs['Type'] not in ('NS', 'SOA'):
            r53.change_resource_record_sets(HostedZoneId=zid, ChangeBatch={'Changes': [{'Action': 'DELETE', 'ResourceRecordSet': rs}]})
    r53.delete_hosted_zone(Id=zid)


def certificate(ns, name, zone_id, domain, **spec):
    x = yaml.safe_load((EX / 'minimal.yaml').read_text())
    x['metadata'] = {'name': 'c', 'namespace': ns}
    x['spec'].update({'name': name, 'domainName': f'app.{domain}', 'dnsZone': zone_id,
                      'aws': {'region': 'us-east-1', 'waitForValidation': False}, **spec})
    return x


def ready(ns, name='c'):
    return wait_for(lambda: condition(get(XR, name, ns), 'Ready').get('status') == 'True' and get(XR, name, ns),
                    what=f'{ns}/{name} Ready')


def describe(acm, arn):
    try:
        return acm.describe_certificate(CertificateArn=arn)['Certificate']
    except ClientError:
        return None


@pytest.fixture
def guarded(namespace):
    """Baseline Guardrail scoped to this test's namespace only."""
    kubectl('label', 'namespace', namespace, f'xrd-e2e={namespace}')
    g = yaml.safe_load((EX / 'guardrail-baseline.yaml').read_text())
    g['metadata']['name'] = namespace
    g['spec']['namespaceSelector'] = {'matchLabels': {'xrd-e2e': namespace}}
    apply(g)
    wait_for(lambda: (get('guardrail.platform.zcentric.com', namespace) or {}).get('status', {}).get('valid') is True,
             what='Guardrail valid')
    yield namespace
    kubectl('delete', 'guardrail.platform.zcentric.com', namespace, check=False)


def test_minimal_ready_with_validation_record(namespace, zone, acm, aws):
    zid, domain = zone
    apply(certificate(namespace, f'{namespace}-min', zid, domain, deletionPolicy='Delete'))
    xr = wait_for(lambda: (x := ready(namespace))['status'].get('validationRecords') and x, what='validation records')
    arn = xr['status']['certificateId']
    cert = describe(acm, arn)
    assert cert['DomainName'] == f'app.{domain}' and cert['Options']['CertificateTransparencyLoggingPreference'] == 'ENABLED'
    # provider IAM scopes ACM by this tag (xrds/certificate/iam/provider-policy.json)
    tags = {t['Key']: t['Value'] for t in acm.list_tags_for_certificate(CertificateArn=arn)['Tags']}
    assert tags['managed-by'] == 'crossplane' and tags['Name'] == f'{namespace}-min'
    rec = xr['status']['validationRecords'][0]
    sets = aws('route53').list_resource_record_sets(HostedZoneId=zid)['ResourceRecordSets']
    assert any(s['Name'].rstrip('.') == rec['name'].rstrip('.') and s['Type'] == 'CNAME' for s in sets)
    conn = secret_data('certificate-c', namespace)  # what the app reads
    assert conn['CERTIFICATE_ARN'] == conn['CERTIFICATE_ID'] == arn and conn['CERTIFICATE_DOMAIN'] == f'app.{domain}'
    kubectl('delete', XR, 'c', '-n', namespace, '--wait', '--timeout=3m')
    wait_for(lambda: describe(acm, arn) is None, what='certificate deleted')


def test_baseline_guardrail_reaches_aws(guarded, zone, acm):
    zid, domain = zone
    apply(certificate(guarded, f'{guarded}-g', zid, domain, deletionPolicy='Delete'))
    xr = ready(guarded)
    assert xr['status']['guardrails']['applied'] == [guarded]
    assert describe(acm, xr['status']['certificateId'])['KeyAlgorithm'] in ('EC_prime256v1', 'EC-prime256v1')


def test_violation_rejected(guarded, zone):
    zid, domain = zone
    apply(certificate(guarded, f'{guarded}-bad', zid, domain, aws={'region': 'us-east-1', 'export': 'ENABLED'}))
    xr = wait_for(lambda: condition(get(XR, 'c', guarded), 'Synced').get('status') == 'False' and get(XR, 'c', guarded),
                  what='Synced=False')
    assert 'export' in condition(xr, 'Synced')['message'] and guarded in condition(xr, 'Synced')['message']
    assert not (xr.get('status') or {}).get('certificateId')


def test_retain_keeps_certificate(namespace, zone, acm):
    zid, domain = zone
    apply(certificate(namespace, f'{namespace}-keep', zid, domain))
    arn = ready(namespace)['status']['certificateId']
    kubectl('delete', XR, 'c', '-n', namespace, '--wait', '--timeout=3m')
    assert describe(acm, arn) is not None
    acm.delete_certificate(CertificateArn=arn)  # the emulator keeps state until restart


def test_schema_rejects_bad_specs(namespace):
    def rejected(obj):
        r = subprocess.run(K + ['apply', '--dry-run=server', '-f', '-'], input=json.dumps(obj), text=True, capture_output=True)
        return r.returncode != 0 and r.stderr
    assert 'should match' in rejected(certificate(namespace, 'Bad_Name', 'Z1', 'example.com'))
    no_block = certificate(namespace, 'ok-name', 'Z1', 'example.com')
    del no_block['spec']['aws']
    assert 'spec.aws is required' in rejected(no_block)
    assert 'spec.gcp is required' in rejected(certificate(namespace, 'ok-name', 'Z1', 'example.com', provider='gcp'))
    no_domain = certificate(namespace, 'ok-name', 'Z1', 'example.com')
    del no_domain['spec']['domainName']
    assert 'domainName' in rejected(no_domain)
