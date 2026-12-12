"""Render tests for NetworkLookup (gcp) against a fake Compute API (networklookup.gcp._get patched)."""
from pathlib import Path

import pytest
import yaml

from harness import run
from registry.xrds.networklookup import gcp

LOOKUP = 'registry.xrds.networklookup.NetworkLookup'
NS = {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': 'default'}}
SETTINGS = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'xrd-registry-settings', 'namespace': 'crossplane-system'},
            'data': {'gcpProject': 'proj-1'}}
C = 'https://compute.googleapis.com/compute/v1'
SELF = f'{C}/projects/net-host-proj/global/networks/main'


def xr(status=None, **gcp_spec):
    x = yaml.safe_load(Path('xrds/networklookup/examples/gcp.yaml').read_text())
    x['spec']['gcp'].update(gcp_spec)
    if status:
        x['status'] = status
    return x


def subnet(name, region, cidr):
    return {'name': name, 'region': f'{C}/projects/net-host-proj/regions/{region}', 'ipCidrRange': cidr,
            'selfLink': f'{C}/projects/net-host-proj/regions/{region}/subnetworks/{name}', 'privateIpGoogleAccess': True}


class FakeCompute:
    def __init__(self):
        self.calls = []
        self.networks = {SELF: {'name': 'main', 'selfLink': SELF}}
        self.error = None

    def get(self, url, params=None):
        self.calls.append((url, params))
        if self.error:
            raise gcp.GCPError(self.error)
        if url.endswith('/aggregated/subnetworks'):
            if not (params or {}).get('pageToken'):
                return {'items': {'regions/us-east1': {'subnetworks': [subnet('b', 'us-east1', '10.1.0.0/24')]},
                                  'regions/us-central1': {'warning': {}}}, 'nextPageToken': 't2'}
            return {'items': {'regions/us-central1': {'subnetworks': [subnet('a', 'us-central1', '10.0.0.0/24')]}}}
        return self.networks.get(url)


@pytest.fixture
def fake(monkeypatch):
    f = FakeCompute()
    monkeypatch.setattr(gcp, '_get', f.get)
    return f


def test_one_network_publishes_network_module_outputs(fake):
    out = run(xr(), LOOKUP, cluster=[NS, SETTINGS])
    st = out['xr']['status']
    assert st['found'] is True and st['message'] == 'Found projects/net-host-proj/global/networks/main'
    g = st['gcp']
    assert g['networkId'] == 'projects/net-host-proj/global/networks/main' and g['projectId'] == 'net-host-proj'
    assert g['networkSelfLink'] == SELF and g['networkName'] == 'main'
    assert g['subnetsNames'] == ['a', 'b'] and g['subnetsRegions'] == ['us-central1', 'us-east1']
    assert g['subnetsIds'] == ['projects/net-host-proj/regions/us-central1/subnetworks/a',
                               'projects/net-host-proj/regions/us-east1/subnetworks/b']
    assert g['subnetsIps'] == ['10.0.0.0/24', '10.1.0.0/24']
    assert fake.calls[1][1]['filter'] == f'network = "{SELF}"'
    assert out['resources'] == {}
    assert len(fake.calls) == 3  # one network get, two subnet pages: no lookup on passes with pending requirements


def test_project_defaults_to_the_registry_setting(fake):
    fake.networks[f'{C}/projects/proj-1/global/networks/main'] = {'name': 'main', 'selfLink': SELF}
    x = xr()
    del x['spec']['gcp']['project']
    assert run(x, LOOKUP, cluster=[NS, SETTINGS])['xr']['status']['gcp']['projectId'] == 'proj-1'
    st = run(x, LOOKUP, cluster=[NS])['xr']['status']
    assert st['found'] is False and 'gcpProject' in st['message']


def test_no_such_network_not_ready(fake):
    st = run(xr(name='nope'), LOOKUP, cluster=[NS, SETTINGS])['xr']['status']
    assert st['found'] is False and st['message'] == '0 networks named nope in project net-host-proj; need exactly one'


def test_rate_limit_and_error_keep_last_result(fake):
    first = run(xr(), LOOKUP, cluster=[NS, SETTINGS])['xr']['status']
    fake.calls.clear()
    again = run(xr(status=first), LOOKUP, cluster=[NS, SETTINGS])['xr']['status']
    assert fake.calls == [] and {k: again[k] for k in ('found', 'gcp', 'lastChecked', 'query')} == \
        {k: first[k] for k in ('found', 'gcp', 'lastChecked', 'query')}
    fake.error = '403 compute.networks.get denied'
    old = {**first, 'lastChecked': '2000-01-01T00:00:00Z'}
    st = run(xr(status=old), LOOKUP, cluster=[NS, SETTINGS])['xr']['status']
    assert st['found'] is True and st['gcp'] == first['gcp'] and 'keeping result' in st['message']
