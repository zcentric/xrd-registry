"""Render tests for NetworkLookup (aws): exactly-one matching, tiers, rate limit, AWS errors."""
import datetime
from pathlib import Path

import boto3
import pytest
import yaml
from botocore.stub import ANY, Stubber

from harness import run
from registry.xrds.networklookup import aws

LOOKUP = 'registry.xrds.networklookup.NetworkLookup'
NS = {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': 'default'}}
CLUSTER = [NS]
VPC = 'vpc-0abc'


def xr(status=None, **aws_spec):
    x = yaml.safe_load(Path('xrds/networklookup/examples/minimal.yaml').read_text())
    x['spec']['aws'].update(aws_spec)
    if status:
        x['status'] = status
    return x


def subnet(sid, name, az, cidr):
    return {'SubnetId': sid, 'VpcId': VPC, 'AvailabilityZone': az, 'CidrBlock': cidr,
            'SubnetArn': f'arn:aws:ec2:us-east-1:111122223333:subnet/{sid}', 'Tags': [{'Key': 'Name', 'Value': name}]}


class FakeAWS:
    """Stubbed boto3 clients handed out by aws._client. Each queued response is used once, so a
    second lookup in one render (e.g. on a pass with pending requirements) fails the test."""

    def __init__(self):
        self.clients = {s: boto3.client(s, region_name='us-east-1', aws_access_key_id='x', aws_secret_access_key='x')
                        for s in ('ec2', 'elasticache', 'rds')}
        self.stubs = {s: Stubber(c) for s, c in self.clients.items()}

    def client(self, service, region):
        return self.clients[service]

    def vpcs(self, vpcs):
        self.stubs['ec2'].add_response('describe_vpcs', {'Vpcs': vpcs})

    def full_vpc(self):
        self.vpcs([{'VpcId': VPC, 'OwnerId': '111122223333', 'CidrBlock': '10.0.0.0/16', 'InstanceTenancy': 'default',
                    'CidrBlockAssociationSet': [{'CidrBlock': '10.0.0.0/16', 'CidrBlockState': {'State': 'associated'}},
                                                {'CidrBlock': '10.1.0.0/16', 'CidrBlockState': {'State': 'associated'}}]}])
        e = self.stubs['ec2']
        e.add_response('describe_subnets', {'Subnets': [
            subnet('subnet-p1', 'main-private-us-east-1a', 'us-east-1a', '10.0.1.0/24'),
            subnet('subnet-p2', 'main-private-us-east-1b', 'us-east-1b', '10.0.2.0/24'),
            subnet('subnet-u1', 'main-public-us-east-1a', 'us-east-1a', '10.0.101.0/24'),
            subnet('subnet-c1', 'main-elasticache-us-east-1a', 'us-east-1a', '10.0.51.0/24'),
            subnet('subnet-c2', 'main-elasticache-us-east-1b', 'us-east-1b', '10.0.52.0/24'),
            subnet('subnet-d1', 'main-db-us-east-1a', 'us-east-1a', '10.0.21.0/24'),
            subnet('subnet-x', 'handmade', 'us-east-1a', '10.0.200.0/24')]}, {'Filters': ANY})
        e.add_response('describe_route_tables', {'RouteTables': [
            {'RouteTableId': 'rtb-main', 'Associations': [{'Main': True}]},
            {'RouteTableId': 'rtb-priv', 'Associations': [{'SubnetId': 'subnet-p1'}, {'SubnetId': 'subnet-p2'}]},
            {'RouteTableId': 'rtb-pub', 'Associations': [{'SubnetId': 'subnet-u1'}]}]}, {'Filters': ANY})
        e.add_response('describe_internet_gateways', {'InternetGateways': [{'InternetGatewayId': 'igw-1'}]}, {'Filters': ANY})
        e.add_response('describe_nat_gateways', {'NatGateways': [
            {'NatGatewayId': 'nat-1', 'NatGatewayAddresses': [{'PublicIp': '203.0.113.7'}]}]}, {'Filter': ANY})
        e.add_response('describe_security_groups', {'SecurityGroups': [{'GroupId': 'sg-default'}]}, {'Filters': ANY})
        e.add_response('describe_network_acls', {'NetworkAcls': [{'NetworkAclId': 'acl-default'}]}, {'Filters': ANY})
        e.add_response('describe_vpc_attribute', {'EnableDnsSupport': {'Value': True}},
                       {'VpcId': VPC, 'Attribute': 'enableDnsSupport'})
        e.add_response('describe_vpc_attribute', {'EnableDnsHostnames': {'Value': False}},
                       {'VpcId': VPC, 'Attribute': 'enableDnsHostnames'})
        self.stubs['elasticache'].add_response('describe_cache_subnet_groups', {'CacheSubnetGroups': [
            {'CacheSubnetGroupName': 'main', 'VpcId': VPC,
             'Subnets': [{'SubnetIdentifier': 'subnet-c1'}, {'SubnetIdentifier': 'subnet-c2'}]},
            {'CacheSubnetGroupName': 'other', 'VpcId': 'vpc-other', 'Subnets': [{'SubnetIdentifier': 'subnet-c1'}]}]}, {})
        self.stubs['rds'].add_response('describe_db_subnet_groups', {'DBSubnetGroups': []}, {})


@pytest.fixture
def fake(monkeypatch):
    f = FakeAWS()
    monkeypatch.setattr(aws, '_client', f.client)
    for s in f.stubs.values():
        s.activate()
    yield f
    for s in f.stubs.values():
        s.assert_no_pending_responses()


def test_one_match_publishes_vpc_module_outputs(fake):
    fake.full_vpc()
    out = run(xr(), LOOKUP, cluster=CLUSTER)
    st = out['xr']['status']
    assert st['found'] is True and st['message'] == f'Found {VPC}'
    a = st['aws']
    assert a['vpcId'] == VPC and a['vpcArn'] == f'arn:aws:ec2:us-east-1:111122223333:vpc/{VPC}'
    assert a['vpcSecondaryCidrBlocks'] == ['10.1.0.0/16']
    assert a['privateSubnets'] == ['subnet-p1', 'subnet-p2']
    assert a['privateRouteTableIds'] == ['rtb-priv']
    assert a['publicSubnets'] == ['subnet-u1'] and a['publicRouteTableIds'] == ['rtb-pub']
    assert a['elasticacheSubnets'] == ['subnet-c1', 'subnet-c2'] and a['elasticacheRouteTableIds'] == ['rtb-main']
    assert a['elasticacheSubnetGroupName'] == 'main' and a['databaseSubnetGroupName'] == ''
    assert a['databaseSubnets'] == ['subnet-d1'] and a['intraSubnets'] == []
    assert 'subnet-x' in a['subnets']
    assert a['azs'] == ['us-east-1a', 'us-east-1b']
    assert a['igwId'] == 'igw-1' and a['natPublicIps'] == ['203.0.113.7']
    assert a['defaultSecurityGroupId'] == 'sg-default' and a['vpcEnableDnsHostnames'] is False


@pytest.mark.parametrize('n', [0, 2])
def test_zero_or_many_matches_not_ready(fake, n):
    fake.vpcs([{'VpcId': f'vpc-{i}', 'OwnerId': '1', 'CidrBlock': '10.0.0.0/16'} for i in range(n)])
    st = run(xr(), LOOKUP, cluster=CLUSTER)['xr']['status']
    assert st['found'] is False and st['message'].startswith(f'{n} VPCs match tags')
    assert st['aws'] == {}


def test_rate_limit_republishes_everything_unchanged(fake):
    fake.full_vpc()
    first = run(xr(), LOOKUP, cluster=CLUSTER)['xr']['status']
    again = run(xr(status=first), LOOKUP, cluster=CLUSTER)['xr']['status']  # no stub queued: any AWS call fails
    for key in ('found', 'message', 'lastChecked', 'query', 'aws'):
        assert again[key] == first[key]


def test_changed_spec_or_old_result_queries_again(fake):
    fake.full_vpc()
    first = run(xr(), LOOKUP, cluster=CLUSTER)['xr']['status']
    fake.vpcs([])
    assert run(xr(status=first, vpcId='vpc-new'), LOOKUP, cluster=CLUSTER)['xr']['status']['found'] is False
    fake.full_vpc()
    old = {**first, 'lastChecked': '2000-01-01T00:00:00Z'}
    assert run(xr(status=old), LOOKUP, cluster=CLUSTER)['xr']['status']['lastChecked'] != old['lastChecked']


def test_aws_error_keeps_last_good_result(fake):
    fake.full_vpc()
    first = run(xr(), LOOKUP, cluster=CLUSTER)['xr']['status']
    fake.stubs['ec2'].add_client_error('describe_vpcs', 'RequestLimitExceeded', 'slow down')
    old = {**first, 'lastChecked': '2000-01-01T00:00:00Z'}
    st = run(xr(status=old), LOOKUP, cluster=CLUSTER)['xr']['status']
    assert st['found'] is True and st['aws'] == first['aws'] and st['lastChecked'] == old['lastChecked']
    assert 'RequestLimitExceeded' in st['message']


def test_aws_error_without_previous_result(fake):
    fake.stubs['ec2'].add_client_error('describe_vpcs', 'UnauthorizedOperation', 'no')
    st = run(xr(), LOOKUP, cluster=CLUSTER)['xr']['status']
    assert st['found'] is False and 'UnauthorizedOperation' in st['message'] and 'lastChecked' not in st


def test_custom_suffixes(fake):
    fake.full_vpc()
    st = run(xr(subnetSuffixes={'elasticache': 'nope', 'database': 'elasticache'}), LOOKUP, cluster=CLUSTER)['xr']['status']
    assert st['aws']['elasticacheSubnets'] == [] and st['aws']['databaseSubnets'] == ['subnet-c1', 'subnet-c2']
