"""Render tests for ZoneLookup (gcp) against a fake Cloud DNS API (zonelookup.gcp._get patched)."""
from pathlib import Path

import pytest
import yaml

from harness import run
from registry.xrds.zonelookup import gcp

LOOKUP = 'registry.xrds.zonelookup.ZoneLookup'
NS = {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': 'default'}}
SETTINGS = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'xrd-registry-settings', 'namespace': 'crossplane-system'},
            'data': {'gcpProject': 'proj-1'}}
D = 'https://dns.googleapis.com/dns/v1/projects/dns-host-proj/managedZones'


def xr(status=None, **gcp_spec):
    x = yaml.safe_load(Path('xrds/zonelookup/examples/gcp.yaml').read_text())
    x['spec']['gcp'].update(gcp_spec)
    if status:
        x['status'] = status
    return x


def zone(name, dns='example.com.', visibility='public'):
    return {'name': name, 'dnsName': dns, 'id': '123' + name[-1], 'visibility': visibility, 'description': name,
            'nameServers': ['ns-cloud-a1.googledomains.com.']}


class FakeDNS:
    def __init__(self):
        self.calls = []
        self.zones = [zone('example-com'), zone('example-com-internal', visibility='private')]
        self.error = None

    def get(self, url, params=None, scope=None):
        self.calls.append((url, params))
        assert scope == gcp.SCOPE
        if self.error:
            raise gcp.GCPError(self.error)
        if url == D:  # list, filtered by dnsName like the API does; two pages
            hits = [z for z in self.zones if z['dnsName'] == params['dnsName']]
            if not params.get('pageToken'):
                return {'managedZones': hits[:1], 'nextPageToken': 't2'}
            return {'managedZones': hits[1:]}
        return next((z for z in self.zones if url == f'{D}/{z["name"]}'), None)


@pytest.fixture
def fake(monkeypatch):
    f = FakeDNS()
    monkeypatch.setattr(gcp, '_get', f.get)
    return f


def test_by_dns_name_and_visibility(fake):
    out = run(xr(), LOOKUP, cluster=[NS, SETTINGS])
    st = out['xr']['status']
    assert st['found'] is True and st['message'] == 'Found example.com. (projects/dns-host-proj/managedZones/example-com)'
    assert st['gcp'] == {'managedZone': 'example-com', 'id': 'projects/dns-host-proj/managedZones/example-com',
                         'managedZoneId': '123m', 'dnsName': 'example.com.', 'visibility': 'public', 'description': 'example-com',
                         'nameServers': ['ns-cloud-a1.googledomains.com.'], 'project': 'dns-host-proj'}
    assert fake.calls[0][1]['dnsName'] == 'example.com.' and len(fake.calls) == 2  # two pages, one lookup
    assert out['resources'] == {}


def test_both_visibilities_match_without_a_filter(fake):
    x = xr()
    del x['spec']['gcp']['visibility']
    st = run(x, LOOKUP, cluster=[NS, SETTINGS])['xr']['status']
    assert st['found'] is False
    assert st['message'] == '2 zones match dnsName example.com in project dns-host-proj; need exactly one'


def test_by_name_checks_dns_name(fake):
    x = xr(name='example-com-internal')
    del x['spec']['gcp']['dnsName'], x['spec']['gcp']['visibility']
    assert run(x, LOOKUP, cluster=[NS, SETTINGS])['xr']['status']['gcp']['visibility'] == 'private'
    st = run(xr(name='example-com', dnsName='other.com'), LOOKUP, cluster=[NS, SETTINGS])['xr']['status']
    assert st['found'] is False and st['message'].startswith('0 zones match name example-com, dnsName other.com')
    st = run(xr(name='nope'), LOOKUP, cluster=[NS, SETTINGS])['xr']['status']
    assert st['found'] is False and st['message'].startswith('0 zones match name nope')


def test_project_defaults_to_the_registry_setting(fake):
    x = xr()
    del x['spec']['gcp']['project']
    st = run(x, LOOKUP, cluster=[NS, SETTINGS])['xr']['status']
    assert fake.calls[0][0].startswith('https://dns.googleapis.com/dns/v1/projects/proj-1/') and st['found'] is False
    st = run(x, LOOKUP, cluster=[NS])['xr']['status']
    assert st['found'] is False and 'gcpProject' in st['message']


def test_rate_limit_and_error_keep_last_result(fake):
    first = run(xr(), LOOKUP, cluster=[NS, SETTINGS])['xr']['status']
    fake.calls.clear()
    again = run(xr(status=first), LOOKUP, cluster=[NS, SETTINGS])['xr']['status']
    assert fake.calls == [] and {k: again[k] for k in ('found', 'gcp', 'lastChecked', 'query')} == \
        {k: first[k] for k in ('found', 'gcp', 'lastChecked', 'query')}
    fake.error = '403 dns.managedZones.list denied'
    old = {**first, 'lastChecked': '2000-01-01T00:00:00Z'}
    st = run(xr(status=old), LOOKUP, cluster=[NS, SETTINGS])['xr']['status']
    assert st['found'] is True and st['gcp'] == first['gcp'] and 'keeping result' in st['message']
