"""Render tests for ZoneLookup (aws): exactly-one matching by name / id / tags / VPC, rate limit, Route53 errors."""
from pathlib import Path

import boto3
import pytest
import yaml
from botocore.stub import ANY, Stubber

from harness import run
from registry.xrds.zonelookup import aws

LOOKUP = 'registry.xrds.zonelookup.ZoneLookup'
NS = {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': 'default'}}
CLUSTER = [NS]
NSERVERS = ['ns-1.awsdns-01.org', 'ns-2.awsdns-02.com']


def xr(status=None, ex='minimal', **aws_spec):
    x = yaml.safe_load(Path(f'xrds/zonelookup/examples/{ex}.yaml').read_text())
    x['spec']['aws'].update(aws_spec)
    if status:
        x['status'] = status
    return x


def zone(zid, name='example.com.', private=False, count=3):
    return {'Id': f'/hostedzone/{zid}', 'Name': name, 'CallerReference': 'r', 'ResourceRecordSetCount': count,
            'Config': {'PrivateZone': private, 'Comment': f'zone {zid}'}}


class FakeRoute53:
    """A stubbed Route53 client handed out by aws._client; each queued response is used once."""

    def __init__(self):
        self.client = boto3.client('route53', region_name='us-east-1', aws_access_key_id='x', aws_secret_access_key='x')
        self.stub = Stubber(self.client)

    def by_name(self, zones, name='example.com', truncated=False, **extra):
        self.stub.add_response('list_hosted_zones_by_name', {
            'HostedZones': zones, 'DNSName': name, 'IsTruncated': truncated, 'MaxItems': '100', **extra},
            {'DNSName': name})

    def get(self, z, vpcs=None):
        self.stub.add_response('get_hosted_zone', {
            'HostedZone': z, 'DelegationSet': {'NameServers': NSERVERS}, **({'VPCs': vpcs} if vpcs else {})},
            {'Id': ANY})


@pytest.fixture
def fake(monkeypatch):
    f = FakeRoute53()
    monkeypatch.setattr(aws, '_client', lambda service, region: f.client)
    f.stub.activate()
    yield f
    f.stub.assert_no_pending_responses()


def test_by_name_publishes_the_zone_outputs(fake):
    z = zone('ZPUB')
    # a private zone of the same name and a longer name sort after it: only the public example.com matches
    fake.by_name([z, zone('ZPRIV', private=True), zone('ZSUB', 'sub.example.com.')])
    fake.get(z)
    out = run(xr(), LOOKUP, cluster=CLUSTER)
    st = out['xr']['status']
    assert st['found'] is True and st['message'] == 'Found example.com (ZPUB)'
    assert st['aws'] == {'zoneId': 'ZPUB', 'arn': 'arn:aws:route53:::hostedzone/ZPUB', 'name': 'example.com',
                         'nameServers': NSERVERS, 'privateZone': False, 'comment': 'zone ZPUB',
                         'resourceRecordSetCount': 3, 'vpcIds': []}
    assert out['resources'] == {}


def test_name_is_case_and_dot_insensitive(fake):
    fake.by_name([zone('ZPUB')], name='Example.COM.')
    fake.get(zone('ZPUB'))
    assert run(xr(name='Example.COM.'), LOOKUP, cluster=CLUSTER)['xr']['status']['aws']['name'] == 'example.com'


def test_follows_truncated_pages_of_the_same_name(fake):
    fake.stub.add_response('list_hosted_zones_by_name', {
        'HostedZones': [zone('ZA', private=True)], 'DNSName': 'example.com', 'IsTruncated': True, 'MaxItems': '1',
        'NextDNSName': 'example.com.', 'NextHostedZoneId': 'ZB'}, {'DNSName': 'example.com'})
    fake.stub.add_response('list_hosted_zones_by_name', {
        'HostedZones': [zone('ZB')], 'IsTruncated': False, 'MaxItems': '1'}, {'DNSName': 'example.com.', 'HostedZoneId': 'ZB'})
    fake.get(zone('ZB'))
    assert run(xr(), LOOKUP, cluster=CLUSTER)['xr']['status']['aws']['zoneId'] == 'ZB'


@pytest.mark.parametrize('zones', [[], [zone('Z1'), zone('Z2')]])
def test_zero_or_many_matches_not_ready(fake, zones):
    fake.by_name(zones)
    st = run(xr(), LOOKUP, cluster=CLUSTER)['xr']['status']
    assert st['found'] is False and st['aws'] == {}
    assert st['message'] == f'{len(zones)} public zones match name example.com; need exactly one'


def test_by_id_takes_either_visibility_and_checks_the_name(fake):
    z = zone('ZPRIV', private=True)
    fake.get(z)
    x = xr(zoneId='ZPRIV')
    del x['spec']['aws']['name']
    assert run(x, LOOKUP, cluster=CLUSTER)['xr']['status']['aws']['privateZone'] is True
    fake.get(z)
    st = run(xr(zoneId='ZPRIV', name='other.com'), LOOKUP, cluster=CLUSTER)['xr']['status']
    assert st['found'] is False and st['message'].startswith('0 zones match id ZPRIV, name other.com')


def test_unknown_id_is_zero_matches(fake):
    fake.stub.add_client_error('get_hosted_zone', 'NoSuchHostedZone', 'nope', expected_params={'Id': 'ZNONE'})
    x = xr(zoneId='ZNONE')
    del x['spec']['aws']['name']
    st = run(x, LOOKUP, cluster=CLUSTER)['xr']['status']
    assert st['found'] is False and st['message'].startswith('0 zones match id ZNONE')


def test_private_zone_by_vpc_and_tags(fake):
    a, b = zone('ZA', 'internal.example.com.', private=True), zone('ZB', 'internal.example.com.', private=True)
    fake.by_name([a, b], name='internal.example.com')
    fake.stub.add_response('list_tags_for_resources', {'ResourceTagSets': [
        {'ResourceType': 'hostedzone', 'ResourceId': 'ZA', 'Tags': [{'Key': 'owner', 'Value': 'platform'}]},
        {'ResourceType': 'hostedzone', 'ResourceId': 'ZB', 'Tags': [{'Key': 'owner', 'Value': 'platform'}]}]},
        {'ResourceType': 'hostedzone', 'ResourceIds': ['ZA', 'ZB']})
    fake.get(a, vpcs=[{'VPCRegion': 'us-east-1', 'VPCId': 'vpc-other'}])
    fake.get(b, vpcs=[{'VPCRegion': 'us-east-1', 'VPCId': 'vpc-0123456789abcdef0'}])
    st = run(xr(ex='full'), LOOKUP, cluster=CLUSTER)['xr']['status']
    assert st['found'] is True and st['aws']['zoneId'] == 'ZB' and st['aws']['vpcIds'] == ['vpc-0123456789abcdef0']


def test_tags_only_lists_every_zone(fake):
    fake.stub.add_response('list_hosted_zones', {'HostedZones': [zone('ZA'), zone('ZB', 'b.com.')], 'Marker': '',
                                                 'IsTruncated': False, 'MaxItems': '100'}, {})
    fake.stub.add_response('list_tags_for_resources', {'ResourceTagSets': [
        {'ResourceType': 'hostedzone', 'ResourceId': 'ZA', 'Tags': [{'Key': 'env', 'Value': 'dev'}]},
        {'ResourceType': 'hostedzone', 'ResourceId': 'ZB', 'Tags': [{'Key': 'env', 'Value': 'prod'}]}]},
        {'ResourceType': 'hostedzone', 'ResourceIds': ['ZA', 'ZB']})
    fake.get(zone('ZB', 'b.com.'))
    x = xr(tags={'env': 'prod'})
    del x['spec']['aws']['name']
    assert run(x, LOOKUP, cluster=CLUSTER)['xr']['status']['aws']['name'] == 'b.com'


def test_rate_limit_republishes_everything_unchanged(fake):
    fake.by_name([zone('ZPUB')])
    fake.get(zone('ZPUB'))
    first = run(xr(), LOOKUP, cluster=CLUSTER)['xr']['status']
    again = run(xr(status=first), LOOKUP, cluster=CLUSTER)['xr']['status']  # nothing queued: any Route53 call fails
    for key in ('found', 'message', 'lastChecked', 'query', 'aws'):
        assert again[key] == first[key]


def test_route53_error_keeps_last_good_result(fake):
    fake.by_name([zone('ZPUB')])
    fake.get(zone('ZPUB'))
    first = run(xr(), LOOKUP, cluster=CLUSTER)['xr']['status']
    fake.stub.add_client_error('list_hosted_zones_by_name', 'Throttling', 'slow down')
    old = {**first, 'lastChecked': '2000-01-01T00:00:00Z'}
    st = run(xr(status=old), LOOKUP, cluster=CLUSTER)['xr']['status']
    assert st['found'] is True and st['aws'] == first['aws'] and 'Throttling' in st['message']


def test_route53_error_without_previous_result(fake):
    fake.stub.add_client_error('list_hosted_zones_by_name', 'AccessDenied', 'no')
    st = run(xr(), LOOKUP, cluster=CLUSTER)['xr']['status']
    assert st['found'] is False and 'AccessDenied' in st['message'] and 'lastChecked' not in st
