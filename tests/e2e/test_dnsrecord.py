"""ZoneLookup + DnsRecord (aws) on OrbStack k8s + aws-emulator. Run: make up install && make e2e XRD=dnsrecord

Each test makes its own Route53 hosted zone with boto3 (unique name: emulator state outlives tests), finds it with a
ZoneLookup and puts records in it."""
import json
import subprocess
import uuid
from pathlib import Path

import pytest
import yaml

from conftest import K, apply, condition, get, kubectl, secret_data, wait_for

pytestmark = pytest.mark.e2e
EX = Path('xrds/dnsrecord/examples')
XR = 'dnsrecord.platform.zcentric.com'
LOOKUP = 'zonelookup.platform.zcentric.com'


@pytest.fixture
def ns(namespace):
    """The test namespace; DnsRecords and ZoneLookups are deleted first (conftest doesn't know these kinds)."""
    yield namespace
    for kind in (XR, LOOKUP):
        kubectl('delete', kind, '--all', '-n', namespace, '--wait', '--timeout=3m', check=False)


@pytest.fixture
def r53(aws):
    return aws('route53')


@pytest.fixture
def zone(r53):
    """A public hosted zone of its own: (zone id, domain). Emptied and deleted afterwards."""
    domain = f'e2e-{uuid.uuid4().hex[:8]}.example.com'
    zid = r53.create_hosted_zone(Name=domain, CallerReference=str(uuid.uuid4()))['HostedZone']['Id'].split('/')[-1]
    yield zid, domain
    for rs in records(r53, zid):
        if rs['Type'] not in ('NS', 'SOA'):
            r53.change_resource_record_sets(HostedZoneId=zid, ChangeBatch={'Changes': [{'Action': 'DELETE', 'ResourceRecordSet': rs}]})
    r53.delete_hosted_zone(Id=zid)


def records(r53, zid):
    return r53.list_resource_record_sets(HostedZoneId=zid)['ResourceRecordSets']


def find(r53, zid, name, rtype='A'):
    return next((r for r in records(r53, zid) if r['Name'].rstrip('.') == name and r['Type'] == rtype), None)


def lookup(ns, domain, name='public'):
    x = yaml.safe_load(Path('xrds/zonelookup/examples/minimal.yaml').read_text())
    x['metadata'] = {'name': name, 'namespace': ns}
    x['spec']['aws']['name'] = domain
    return x


def record(ns, xr_name='api', **spec):
    x = yaml.safe_load((EX / 'minimal.yaml').read_text())
    x['metadata'] = {'name': xr_name, 'namespace': ns}
    x['spec'].update({'name': f'{ns}-{xr_name}'[:63].rstrip('-'), **spec})
    return x


def ready(kind, ns, name):
    return wait_for(lambda: condition(get(kind, name, ns), 'Ready').get('status') == 'True' and get(kind, name, ns),
                    what=f'{kind} {ns}/{name} Ready')


@pytest.fixture
def guarded(ns):
    """Baseline Guardrail scoped to this test's namespace only."""
    kubectl('label', 'namespace', ns, f'xrd-e2e={ns}')
    g = yaml.safe_load((EX / 'guardrail-baseline.yaml').read_text())
    g['metadata']['name'] = ns
    g['spec']['namespaceSelector'] = {'matchLabels': {'xrd-e2e': ns}}
    apply(g)
    wait_for(lambda: (get('guardrail.platform.zcentric.com', ns) or {}).get('status', {}).get('valid') is True,
             what='Guardrail valid')
    yield ns
    kubectl('delete', 'guardrail.platform.zcentric.com', ns, check=False)


def test_lookup_then_record_in_the_zone(ns, zone, r53):
    zid, domain = zone
    apply(lookup(ns, domain))
    st = ready(LOOKUP, ns, 'public')['status']
    assert st['found'] is True and st['aws']['zoneId'] == zid and st['aws']['name'] == domain
    assert st['aws']['arn'].endswith(f':hostedzone/{zid}') and st['aws']['privateZone'] is False

    apply(record(ns, deletionPolicy='Delete'))
    xr = wait_for(lambda: (x := ready(XR, ns, 'api'))['status'].get('fqdn') and x, what='fqdn published')
    assert xr['status']['fqdn'] == f'api.{domain}' and xr['status']['zoneId'] == zid
    rs = find(r53, zid, f'api.{domain}')
    assert rs and rs['TTL'] == 300 and [r['Value'] for r in rs['ResourceRecords']] == ['203.0.113.10']
    assert secret_data('dnsrecord-api', ns) == {'DNSRECORD_FQDN': f'api.{domain}'}

    # a changed value reaches Route53
    apply(record(ns, deletionPolicy='Delete', records=['203.0.113.11'], ttl=60))
    wait_for(lambda: (r := find(r53, zid, f'api.{domain}')) and r['TTL'] == 60
             and [x['Value'] for x in r['ResourceRecords']] == ['203.0.113.11'], what='record updated')

    kubectl('delete', XR, 'api', '-n', ns, '--wait', '--timeout=3m')
    wait_for(lambda: find(r53, zid, f'api.{domain}') is None, what='record deleted')


def test_apex_txt_and_waiting_for_the_lookup(ns, zone, r53):
    zid, domain = zone
    apply(record(ns, 'txt', zoneRef={'name': 'later'}, recordName='@', type='TXT', records=['v=spf1 -all'],
                 deletionPolicy='Delete'))
    xr = wait_for(lambda: 'Waiting for ZoneLookup later' in ((x := get(XR, 'txt', ns)) or {}).get('status', {}).get('message', '')
                  and x, what='waiting for the lookup')
    assert condition(xr, 'Ready').get('status') != 'True' and find(r53, zid, domain, 'TXT') is None
    apply(lookup(ns, domain, name='later'))
    ready(XR, ns, 'txt')
    rs = wait_for(lambda: find(r53, zid, domain, 'TXT'), what='apex TXT record')
    assert [r['Value'] for r in rs['ResourceRecords']] == ['"v=spf1 -all"']


def test_lookup_of_a_missing_zone_is_not_ready(ns):
    apply(lookup(ns, f'missing-{uuid.uuid4().hex[:8]}.example.com'))
    st = wait_for(lambda: (get(LOOKUP, 'public', ns) or {}).get('status', {}).get('lastChecked')
                  and get(LOOKUP, 'public', ns)['status'], what='lookup checked')
    assert st['found'] is False and st['message'].startswith('0 public zones match name')


def test_baseline_guardrail_reaches_route53(guarded, zone, r53):
    zid, domain = zone
    apply(lookup(guarded, domain))
    apply(record(guarded, deletionPolicy='Delete'))
    xr = ready(XR, guarded, 'api')
    assert xr['status']['guardrails']['applied'] == [guarded]
    assert find(r53, zid, f'api.{domain}')['TTL'] == 300


def test_violation_rejected(guarded, zone, r53):
    zid, domain = zone
    apply(lookup(guarded, domain))
    apply(record(guarded, 'ns', recordName='sub', type='NS', records=['ns1.example.net.']))
    xr = wait_for(lambda: condition(get(XR, 'ns', guarded), 'Synced').get('status') == 'False' and get(XR, 'ns', guarded),
                  what='Synced=False')
    msg = condition(xr, 'Synced')['message']
    assert 'NS' in msg and guarded in msg
    assert find(r53, zid, f'sub.{domain}', 'NS') is None


def test_retain_keeps_the_record(ns, zone, r53):
    zid, domain = zone
    apply(lookup(ns, domain))
    apply(record(ns, 'keep', recordName='keep'))
    ready(XR, ns, 'keep')
    wait_for(lambda: find(r53, zid, f'keep.{domain}'), what='record created')
    kubectl('delete', XR, 'keep', '-n', ns, '--wait', '--timeout=3m')
    assert find(r53, zid, f'keep.{domain}') is not None  # the zone fixture removes it


def test_schema_rejects_bad_specs(ns):
    def rejected(obj):
        r = subprocess.run(K + ['apply', '--dry-run=server', '-f', '-'], input=json.dumps(obj), text=True, capture_output=True)
        return r.returncode != 0 and r.stderr
    assert 'should match' in rejected(record(ns, name='Bad_Name'))
    no_block = record(ns)
    del no_block['spec']['aws']
    assert 'spec.aws is required' in rejected(no_block)
    assert 'spec.gcp is required' in rejected(record(ns, provider='gcp'))
    no_zone = record(ns)
    del no_zone['spec']['zoneRef']
    assert 'set spec.zoneRef' in rejected(no_zone)
    assert 'Unsupported value' in rejected(record(ns, type='BOGUS'))
    no_id = lookup(ns, 'example.com')
    no_id['spec']['aws'] = {'privateZone': True}
    assert 'set name, zoneId or tags' in rejected(no_id)
