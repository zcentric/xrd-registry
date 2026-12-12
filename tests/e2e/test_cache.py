"""NetworkLookup + Cache on OrbStack k8s + aws-emulator. Run: make up install && make e2e XRD=cache"""
import json
import subprocess
import uuid

import pytest
import yaml

from conftest import K, apply, condition, get, kubectl, secret_data, wait_for

pytestmark = pytest.mark.e2e
CACHE, LOOKUP = 'cache.platform.zcentric.com', 'networklookup.platform.zcentric.com'


RUN = uuid.uuid4().hex[:5]  # emulator state outlives runs and Retain orphans caches: AWS names are per run


@pytest.fixture(scope='session')
def vpc(aws):
    """One VPC per session, laid out like terraform-aws-modules/vpc names it, shared by every test."""
    ec2 = aws('ec2')
    tag = f'e2e-net-{RUN}'
    v = ec2.create_vpc(CidrBlock='10.20.0.0/16', TagSpecifications=[
        {'ResourceType': 'vpc', 'Tags': [{'Key': 'Name', 'Value': tag}]}])['Vpc']['VpcId']
    ids = {}
    for i, (tier, az) in enumerate([('private', 'a'), ('private', 'b'), ('elasticache', 'a'), ('elasticache', 'b')]):
        sid = ec2.create_subnet(VpcId=v, CidrBlock=f'10.20.{i}.0/24', AvailabilityZone=f'us-east-1{az}', TagSpecifications=[
            {'ResourceType': 'subnet', 'Tags': [{'Key': 'Name', 'Value': f'{tag}-{tier}-us-east-1{az}'}]}])['Subnet']['SubnetId']
        ids.setdefault(tier, []).append(sid)
    yield {'id': v, 'tag': tag, **ids}
    # Untag rather than delete: Retained caches still hold the subnets.
    ec2.delete_tags(Resources=[v], Tags=[{'Key': 'Name'}])


def aws_name(test: str) -> str:
    return f'e2e-{RUN}-{test}'


def lookup(ns, tag=None, **aws):
    return {'apiVersion': 'platform.zcentric.com/v1alpha1', 'kind': 'NetworkLookup',
            'metadata': {'name': 'main', 'namespace': ns},
            'spec': {'provider': 'aws', 'aws': {'region': 'us-east-1', 'vpcTags': {'Name': tag or ns}, **aws}}}


def cache(ns, name, **spec):
    x = yaml.safe_load(open('xrds/cache/examples/minimal.yaml'))
    x['metadata'] = {'name': 'c', 'namespace': ns}
    x['spec'].update({'name': name, **spec})
    return x


def ready(kind, name, ns, timeout=300):
    return wait_for(lambda: condition(get(kind, name, ns), 'Ready').get('status') == 'True' and get(kind, name, ns),
                    timeout=timeout, what=f'{kind} {ns}/{name} Ready')


def replication_group(aws, name):
    try:
        return aws('elasticache').describe_replication_groups(ReplicationGroupId=name)['ReplicationGroups'][0]
    except aws('elasticache').exceptions.ReplicationGroupNotFoundFault:
        return None


def test_lookup_publishes_vpc(namespace, vpc):
    apply(lookup(namespace, vpc['tag']))
    st = ready(LOOKUP, 'main', namespace)['status']
    assert st['found'] is True and st['aws']['vpcId'] == vpc['id']
    assert sorted(st['aws']['privateSubnets']) == sorted(vpc['private'])
    assert sorted(st['aws']['elasticacheSubnets']) == sorted(vpc['elasticache'])
    assert st['aws']['azs'] == ['us-east-1a', 'us-east-1b']


def test_lookup_no_match_not_ready(namespace):
    apply(lookup(namespace))
    st = wait_for(lambda: (get(LOOKUP, 'main', namespace) or {}).get('status', {}).get('message'), what='message')
    assert st.startswith('0 VPCs match')
    assert condition(get(LOOKUP, 'main', namespace), 'Ready').get('status') != 'True'


def test_cache_waits_for_network_then_builds(namespace, vpc, aws):
    name = aws_name('build')
    apply(cache(namespace, name))
    msg = wait_for(lambda: (get(CACHE, 'c', namespace) or {}).get('status', {}).get('message'), what='waiting message')
    assert msg == 'Waiting for NetworkLookup main: not found'
    assert not json.loads(kubectl('get', 'managed', '-n', namespace, '-o', 'json'))['items']

    apply(lookup(namespace, vpc['tag']))
    xr = ready(CACHE, 'c', namespace)
    assert xr['status']['aws']['replicationGroupPrimaryEndpointAddress']
    conn = secret_data('c-connection', namespace)  # what the app reads
    assert conn['CACHE_HOST'] == xr['status']['endpoint']['address'] and conn['CACHE_PORT'] == '6379'
    assert conn['CACHE_TLS'] == 'true' and conn['CACHE_URL'].startswith('rediss://')
    assert xr['status']['endpoint']['address'] == xr['status']['aws']['replicationGroupPrimaryEndpointAddress']
    rg = replication_group(aws, name)
    assert rg['AtRestEncryptionEnabled'] and rg['TransitEncryptionEnabled']
    sg_id = xr['status']['aws']['securityGroupId']
    assert aws('ec2').describe_security_groups(GroupIds=[sg_id])['SecurityGroups'][0]['VpcId'] == vpc['id']
    group = aws('elasticache').describe_cache_subnet_groups(CacheSubnetGroupName=name)['CacheSubnetGroups'][0]
    assert sorted(s['SubnetIdentifier'] for s in group['Subnets']) == sorted(vpc['elasticache'])
    # provider IAM scopes every change by this tag (xrds/cache/iam/provider-policy.json)
    for arn in (rg['ARN'], group['ARN']):
        tags = aws('elasticache').list_tags_for_resource(ResourceName=arn)['TagList']
        assert {'Key': 'managed-by', 'Value': 'crossplane'} in tags, arn
    sg = aws('ec2').describe_security_groups(GroupIds=[sg_id])['SecurityGroups'][0]
    assert {'Key': 'managed-by', 'Value': 'crossplane'} in sg['Tags']


def test_guardrail_rejects_plaintext_mode(namespace, vpc, aws):
    kubectl('label', 'namespace', namespace, f'xrd-e2e={namespace}')
    g = yaml.safe_load(open('xrds/cache/examples/guardrail-baseline.yaml'))
    g['metadata']['name'] = namespace
    g['spec']['namespaceSelector'] = {'matchLabels': {'xrd-e2e': namespace}}
    apply(g)
    try:
        wait_for(lambda: (get('guardrail.platform.zcentric.com', namespace) or {}).get('status', {}).get('valid') is True,
                 what='Guardrail valid')
        apply(lookup(namespace, vpc['tag']))
        name = aws_name('bad')
        apply(cache(namespace, name, aws={'nodeType': 'cache.t4g.micro', 'transitEncryptionMode': 'preferred'}))
        xr = wait_for(lambda: condition(get(CACHE, 'c', namespace), 'Synced').get('status') == 'False' and get(CACHE, 'c', namespace),
                      what='Synced=False')
        assert 'aws.transitEncryptionMode' in condition(xr, 'Synced')['message']
        assert replication_group(aws, name) is None
    finally:
        kubectl('delete', 'guardrail.platform.zcentric.com', namespace, check=False)


def test_auth_token_copied_to_connection_secret(namespace, vpc):
    apply({'apiVersion': 'v1', 'kind': 'Secret', 'metadata': {'name': 'tok', 'namespace': namespace},
           'stringData': {'token': 'a-long-enough-auth-token-123'}})
    apply(lookup(namespace, vpc['tag']))
    apply(cache(namespace, aws_name('auth'), aws={'nodeType': 'cache.t4g.micro',
                                                  'authTokenSecretRef': {'name': 'tok', 'key': 'token'}}))
    ready(CACHE, 'c', namespace)
    conn = secret_data('c-connection', namespace)
    assert conn['CACHE_AUTH_TOKEN'] == 'a-long-enough-auth-token-123'
    assert conn['CACHE_URL'].startswith('rediss://:a-long-enough-auth-token-123@')


@pytest.mark.parametrize('policy,kept', [('Retain', True), ('Force', False)])
def test_deletion_policy(namespace, vpc, aws, policy, kept):
    name = aws_name(policy.lower())
    apply(lookup(namespace, vpc['tag']))
    apply(cache(namespace, name, deletionPolicy=policy))
    ready(CACHE, 'c', namespace)
    kubectl('delete', CACHE, 'c', '-n', namespace, '--wait', '--timeout=5m')
    if kept:
        assert replication_group(aws, name) is not None
    else:
        wait_for(lambda: replication_group(aws, name) is None, what='replication group deleted')


def test_schema_rejects_bad_specs(namespace):
    def rejected(obj):
        r = subprocess.run(K + ['apply', '--dry-run=server', '-f', '-'], input=json.dumps(obj), text=True, capture_output=True)
        return r.returncode != 0 and r.stderr
    assert 'Too long' in rejected(cache(namespace, 'x' * 41)) or 'may not be longer' in rejected(cache(namespace, 'x' * 41))
    no_net = cache(namespace, 'ok-name')
    del no_net['spec']['networkRef']
    assert 'set networkRef or aws.subnetIds' in rejected(no_net)
    assert 'gcp.valkey is for engine valkey' in rejected(cache(namespace, 'ok-name', gcp={'valkey': {}}))
    assert 'shards needs clusterMode' in rejected(cache(namespace, 'ok-name', shards=2))
    no_block = cache(namespace, 'ok-name')
    del no_block['spec']['aws']
    assert 'spec.aws is required' in rejected(no_block)
