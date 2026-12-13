"""Render tests for DnsRecord on AWS (Route53 Record) and GCP (Cloud DNS RecordSet). Guardrail engine itself: tests/core."""
import base64
import copy
from pathlib import Path

import pytest
import yaml

from harness import fatal, run
from registry.xrds.dnsrecord import zone

REC = 'registry.xrds.dnsrecord.DnsRecord'
EX = Path('xrds/dnsrecord/examples')
NS = {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': 'default'}}
SETTINGS = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'xrd-registry-settings', 'namespace': 'crossplane-system'},
            'data': {'gcpProject': 'proj-1'}}
ZONE = {'apiVersion': 'platform.zcentric.com/v1alpha1', 'kind': 'ZoneLookup', 'metadata': {'name': 'public', 'namespace': 'default'},
        'status': {'conditions': [{'type': 'Ready', 'status': 'True'}], 'found': True,
                   'aws': {'zoneId': 'ZPUB', 'name': 'example.com', 'privateZone': False},
                   'gcp': {'managedZone': 'example-com', 'dnsName': 'example.com.', 'project': 'dns-host-proj'}}}
CLUSTER = [NS, SETTINGS, ZONE]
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


def live(out):
    """Observed state after everything from `out` was created."""
    obs = {k: v for k, v in out['resources'].items() if 'spec' not in v}  # the connection Secret
    for k, v in out['resources'].items():
        if 'spec' in v:
            fp = v['spec']['forProvider']
            at = {'id': 'rec-1', 'fqdn': fp['name']} if v['kind'] == 'Record' else {'id': f'projects/x/rrsets/{fp["name"]}'}
            obs[k] = {**v, 'status': {'atProvider': at}}
    return obs


def render(x, cluster=CLUSTER):
    out = run(x, REC, cluster=cluster)
    return out if fatal(out) else run(x, REC, observed=live(out), cluster=cluster)


def ok(out):
    assert not fatal(out), fatal(out)
    return out


def fp(out):
    return out['resources']['record']['spec']['forProvider']


def secret(out):
    return {k: base64.b64decode(v).decode() for k, v in out['resources']['connection-secret']['data'].items()}


# ---- record names ------------------------------------------------------------------------

@pytest.mark.parametrize('given,want', [
    ('api', 'api.example.com'), ('a.b', 'a.b.example.com'), ('', 'example.com'), ('@', 'example.com'),
    ('api.example.com', 'api.example.com'), ('API.Example.com', 'API.Example.com'), ('example.com', 'example.com'),
    ('api.example.com.', 'api.example.com'), ('*.example.com', '*.example.com'), ('_dmarc', '_dmarc.example.com')])
def test_fqdn(given, want):
    assert zone.fqdn(given, 'example.com') == want


def test_fqdn_outside_the_zone_or_without_a_domain():
    with pytest.raises(ValueError, match='not in zone example.com'):
        zone.fqdn('api.other.com.', 'example.com')
    with pytest.raises(ValueError, match='apex'):
        zone.fqdn('@', None)
    assert zone.fqdn('api', None) == 'api'  # Route53 completes it with the zone's name


# ---- AWS ---------------------------------------------------------------------------------

def test_aws_minimal():
    out = ok(render(example('minimal')))
    assert set(out['resources']) == {'record', 'connection-secret'}
    r = out['resources']['record']
    assert (r['apiVersion'], r['kind']) == ('route53.aws.m.upbound.io/v1beta1', 'Record')
    assert fp(out) == {'zoneId': 'ZPUB', 'name': 'api.example.com', 'type': 'A', 'ttl': 300, 'records': ['203.0.113.10']}
    assert r['spec']['managementPolicies'] == RETAIN
    assert r['spec']['providerConfigRef'] == {'kind': 'ClusterProviderConfig', 'name': 'default'}
    st = out['xr']['status']
    assert st['fqdn'] == 'api.example.com' and st['zoneId'] == 'ZPUB'
    assert st['aws'] == {'id': 'rec-1', 'fqdn': 'api.example.com', 'name': 'api.example.com', 'type': 'A', 'zoneId': 'ZPUB'}
    assert secret(out) == {'DNSRECORD_FQDN': 'api.example.com'}
    assert out['resources']['connection-secret']['metadata']['name'] == 'dnsrecord-api'


def test_aws_full_example():
    out = ok(render(example('full')))
    assert fp(out) == {'zoneId': 'ZPUB', 'name': 'api.example.com', 'type': 'A', 'ttl': 60,
                       'records': ['203.0.113.10', '203.0.113.11'], 'setIdentifier': 'blue',
                       'weightedRoutingPolicy': {'weight': 90}, 'healthCheckId': '0f3a7c2e-1b4d-4e8a-9c6f-123456789abc',
                       'allowOverwrite': False}
    assert out['resources']['record']['spec']['managementPolicies'] == ['*']
    assert out['resources']['connection-secret']['metadata']['name'] == 'api-dns'


def test_aws_alias_and_module_names():
    x = xr({'alias': {'name': 'lb-1.us-east-1.elb.amazonaws.com', 'zoneId': 'Z35SXDOTRQ7X7K'}}, records=None, ttl=30)
    del x['spec']['records']
    f = fp(ok(render(x)))
    assert f['alias'] == {'name': 'lb-1.us-east-1.elb.amazonaws.com', 'zoneId': 'Z35SXDOTRQ7X7K', 'evaluateTargetHealth': False}
    assert 'ttl' not in f and 'records' not in f  # Route53 takes the alias target's TTL
    x['spec']['aws'] = {'alias': {'name': 'www.example.com', 'zoneId': 'self', 'evaluateTargetHealth': True}}
    assert fp(ok(render(x)))['alias'] == {'name': 'www.example.com', 'zoneId': 'ZPUB', 'evaluateTargetHealth': True}
    assert 'no values' in fatal(render(xr({'alias': {'name': 'a', 'zoneId': 'self'}})))[0]
    # module fields win over recordName: name is relative, fullName as is
    assert fp(ok(render(xr({'name': 'v2'}))))['name'] == 'v2.example.com'
    assert fp(ok(render(xr({'fullName': 'other.example.com.', 'name': 'v2'}))))['name'] == 'other.example.com'


def test_aws_routing_policies_and_coordinates():
    f = fp(ok(render(xr({'setIdentifier': 'eu', 'geoproximityRoutingPolicy': {
        'coordinates': [{'latitude': 49.22, 'longitude': -74.01}], 'bias': 10}}))))
    assert f['geoproximityRoutingPolicy'] == {'coordinates': [{'latitude': '49.22', 'longitude': '-74.01'}], 'bias': 10}


def test_aws_cloud_fields_win_over_root():
    f = fp(ok(render(xr({'type': 'AAAA', 'ttl': 10, 'records': ['2001:db8::1']}))))
    assert (f['type'], f['ttl'], f['records']) == ('AAAA', 10, ['2001:db8::1'])


def test_aws_explicit_zone_wins_and_needs_no_lookup():
    x = xr({'zoneId': 'ZOTHER'})
    out = ok(render(x, cluster=[NS, SETTINGS]))  # no ZoneLookup in the cluster: not needed
    # zone's name unknown: the relative name goes to the provider, which appends the zone's name
    assert fp(out)['zoneId'] == 'ZOTHER' and fp(out)['name'] == 'api'
    assert out['xr']['status']['fqdn'] == 'api'  # atProvider.fqdn of the fake; the real provider reports the full name
    del x['spec']['zoneRef']
    assert fp(ok(render(x | {'spec': {**x['spec'], 'recordName': 'api.example.org.'}}, cluster=[NS])))['name'] == 'api.example.org'


def test_aws_secret_waits_for_the_fqdn_when_the_zone_name_is_unknown():
    out = ok(run(xr({'zoneId': 'ZOTHER'}), REC, cluster=[NS]))
    assert 'connection-secret' not in out['resources'] and 'fqdn' not in out['xr']['status']


def test_rejections():
    assert 'not in zone example.com' in fatal(render(xr(recordName='api.other.com.')))[0]
    x = xr()
    del x['spec']['records']
    assert 'needs values' in fatal(render(x))[0]
    x = xr()
    del x['spec']['zoneRef']
    assert 'spec.zoneRef' in fatal(render(x))[0]  # the schema's CEL catches this first
    gcp_only = copy.deepcopy(ZONE)
    del gcp_only['status']['aws']
    assert 'has no aws zone' in fatal(render(xr(), cluster=[NS, SETTINGS, gcp_only]))[0]


def test_dependency_missing_on_create_and_lost_on_live_xr():
    first = run(xr(), REC, cluster=[NS, SETTINGS])
    assert not fatal(first) and first['resources'] == {}
    assert first['xr']['status']['message'] == 'Waiting for ZoneLookup public: not found'
    out = ok(render(xr()))
    x = xr()
    x['status'] = out['xr']['status']
    lost = run(x, REC, observed=live(out), cluster=[NS, SETTINGS])
    assert set(lost['resources']) == {'record', 'connection-secret'}
    assert lost['resources']['record']['spec']['forProvider'] == fp(out)
    assert lost['xr']['status']['fqdn'] == 'api.example.com'  # last-known outputs stay published
    unready = copy.deepcopy(ZONE)
    unready['status'] = {'conditions': [{'type': 'Ready', 'status': 'False'}], 'message': '0 public zones match name example.com'}
    msg = run(xr(), REC, cluster=[NS, SETTINGS, unready])['xr']['status']['message']
    assert msg == 'Waiting for ZoneLookup public: 0 public zones match name example.com'


def test_baseline_guardrail():
    g = example('guardrail-baseline')
    out = ok(render(xr(), cluster=CLUSTER + [g]))
    assert fp(out)['allowOverwrite'] is False and fp(out)['ttl'] == 300
    assert out['resources']['record']['spec']['managementPolicies'] == RETAIN
    assert out['xr']['status']['guardrails']['applied'] == ['dnsrecord-baseline']
    assert fp(ok(render(xr(ttl=60), cluster=CLUSTER + [g])))['ttl'] == 60  # a default, not a lock
    assert 'allowOverwrite' in fatal(render(xr({'allowOverwrite': True}), cluster=CLUSTER + [g]))[0]
    assert 'forbidden' in fatal(render(xr(type='NS'), cluster=CLUSTER + [g]))[0]
    assert 'forbidden' in fatal(render(xr({'type': 'SOA'}), cluster=CLUSTER + [g]))[0]
    assert 'Force' in fatal(render(xr(deletionPolicy='Force'), cluster=CLUSTER + [g]))[0]


def test_deletion_policies():
    assert ok(render(xr()))['resources']['record']['spec']['managementPolicies'] == RETAIN
    for policy in ('Delete', 'Force'):
        assert render(xr(deletionPolicy=policy))['resources']['record']['spec']['managementPolicies'] == ['*']


def test_reserved_tags_rejected():
    assert 'managed-by' in fatal(render(xr(tags={'managed-by': 'me'})))[0]
    assert 'tags' not in fp(ok(render(xr(tags={'team': 'a'}))))  # records can't be tagged


# ---- GCP ---------------------------------------------------------------------------------

def test_gcp_minimal():
    out = ok(render(example('gcp-minimal')))
    r = out['resources']['record']
    assert (r['apiVersion'], r['kind']) == ('dns.gcp.m.upbound.io/v1beta1', 'RecordSet')
    assert fp(out) == {'project': 'dns-host-proj', 'managedZone': 'example-com', 'name': 'api.example.com.', 'type': 'A',
                       'ttl': 300, 'rrdatas': ['203.0.113.10']}
    st = out['xr']['status']
    assert st['fqdn'] == 'api.example.com' and st['zoneId'] == 'projects/dns-host-proj/managedZones/example-com'
    assert st['gcp']['name'] == 'api.example.com.' and st['gcp']['id'].startswith('projects/x/rrsets/')
    assert secret(out) == {'DNSRECORD_FQDN': 'api.example.com'}


def test_gcp_full_example_explicit_zone_and_wrr():
    out = ok(render(example('gcp-full'), cluster=[NS, SETTINGS]))
    assert fp(out) == {'project': 'dns-host-proj', 'managedZone': 'example-com', 'name': 'example.com.', 'type': 'A',
                       'ttl': 60, 'routingPolicy': {'wrr': [{'weight': 90, 'rrdatas': ['203.0.113.10']},
                                                            {'weight': 10, 'rrdatas': ['203.0.113.20']}]}}


def test_gcp_module_name_and_project_fallback():
    assert fp(ok(render(gxr({'name': ''}))))['name'] == 'example.com.'
    assert fp(ok(render(gxr({'name': 'www'}))))['name'] == 'www.example.com.'
    out = ok(render(gxr({'managedZone': 'z', 'domain': 'example.org'}), cluster=[NS, SETTINGS]))
    assert (fp(out)['project'], fp(out)['name']) == ('proj-1', 'api.example.org.')
    assert 'gcp.domain' in fatal(render(gxr({'managedZone': 'z'}, recordName='@'), cluster=[NS, SETTINGS]))[0]
    assert 'gcp.domain' in fatal(render(gxr({'managedZone': 'z', 'name': ''}), cluster=[NS, SETTINGS]))[0]


def test_gcp_geo_policy_and_dependency():
    out = ok(render(gxr({'routingPolicy': {'geo': [{'location': 'us-east1', 'records': ['203.0.113.1']}]}})))
    assert fp(out)['routingPolicy'] == {'geo': [{'location': 'us-east1', 'rrdatas': ['203.0.113.1']}]}
    first = run(gxr(), REC, cluster=[NS, SETTINGS])
    assert first['resources'] == {} and 'Waiting for ZoneLookup public' in first['xr']['status']['message']
