"""NetworkLookup + FileShare (aws: EFS) on OrbStack k8s + aws-emulator. Run: make up install && make e2e XRD=fileshare"""
import json
import subprocess
import uuid
from pathlib import Path

import pytest
import yaml

from conftest import K, apply, condition, get, kubectl, secret_data, wait_for

pytestmark = pytest.mark.e2e
EX = Path('xrds/fileshare/examples')
XR, LOOKUP = 'fileshare.platform.zcentric.com', 'networklookup.platform.zcentric.com'
RUN = uuid.uuid4().hex[:5]  # emulator state outlives runs and Retain orphans file systems: AWS names are per run


@pytest.fixture(scope='module')
def vpc(aws):
    """A VPC with private subnets in two AZs, named like terraform-aws-modules/vpc does."""
    ec2 = aws('ec2')
    tag = f'e2e-fs-{RUN}'
    v = ec2.create_vpc(CidrBlock='10.40.0.0/16', TagSpecifications=[
        {'ResourceType': 'vpc', 'Tags': [{'Key': 'Name', 'Value': tag}]}])['Vpc']['VpcId']
    ids = []
    for i, az in enumerate('ab'):
        ids.append(ec2.create_subnet(VpcId=v, CidrBlock=f'10.40.{i}.0/24', AvailabilityZone=f'us-east-1{az}', TagSpecifications=[
            {'ResourceType': 'subnet', 'Tags': [{'Key': 'Name', 'Value': f'{tag}-private-us-east-1{az}'}]}])['Subnet']['SubnetId'])
    yield {'id': v, 'tag': tag, 'private': ids}
    ec2.delete_tags(Resources=[v], Tags=[{'Key': 'Name'}])  # untag: Retained file systems may still hold the subnets


@pytest.fixture(scope='module')
def efs(aws):
    return aws('efs')


def lookup(ns, tag):
    return {'apiVersion': 'platform.zcentric.com/v1alpha1', 'kind': 'NetworkLookup', 'metadata': {'name': 'main', 'namespace': ns},
            'spec': {'provider': 'aws', 'aws': {'region': 'us-east-1', 'vpcTags': {'Name': tag}}}}


def fileshare(ns, test, ex='minimal', **spec):
    x = yaml.safe_load((EX / f'{ex}.yaml').read_text())
    x['metadata'] = {'name': 'f', 'namespace': ns}
    x['spec'].update({'name': f'e2e-{RUN}-{test}', **spec})
    x['spec']['aws']['securityGroupIngressRules'] = {'vpc': {'cidrIpv4': '10.40.0.0/16'}}
    return x


def ready(ns, kind=XR, name='f', timeout=420):
    return wait_for(lambda: condition(get(kind, name, ns), 'Ready').get('status') == 'True' and get(kind, name, ns),
                    timeout=timeout, what=f'{ns}/{name} Ready')


def file_system(efs, fs_id):
    try:
        return efs.describe_file_systems(FileSystemId=fs_id)['FileSystems'][0]
    except efs.exceptions.FileSystemNotFound:
        return None


def test_waits_for_network_then_builds(namespace, vpc, aws, efs):
    apply(fileshare(namespace, 'build'))
    msg = wait_for(lambda: (get(XR, 'f', namespace) or {}).get('status', {}).get('message'), what='waiting message')
    assert msg == 'Waiting for NetworkLookup main: not found'
    assert not json.loads(kubectl('get', 'managed', '-n', namespace, '-o', 'json'))['items']

    apply(lookup(namespace, vpc['tag']))
    xr = ready(namespace)
    st = xr['status']['aws']
    fs = file_system(efs, st['id'])
    assert fs['Encrypted'] is True
    assert {'Key': 'managed-by', 'Value': 'crossplane'} in fs['Tags']  # provider IAM scopes every change by this tag
    mts = efs.describe_mount_targets(FileSystemId=st['id'])['MountTargets']
    assert sorted(m['SubnetId'] for m in mts) == sorted(vpc['private'])
    groups = efs.describe_mount_target_security_groups(MountTargetId=mts[0]['MountTargetId'])['SecurityGroups']
    assert groups == [st['securityGroupId']]
    sg = aws('ec2').describe_security_groups(GroupIds=[st['securityGroupId']])['SecurityGroups'][0]
    assert sg['VpcId'] == vpc['id'] and {'Key': 'managed-by', 'Value': 'crossplane'} in sg['Tags']
    policy = json.loads(efs.describe_file_system_policy(FileSystemId=st['id'])['Policy'])
    assert 'NonSecureTransport' in [s['Sid'] for s in policy['Statement']]
    assert efs.describe_backup_policy(FileSystemId=st['id'])['BackupPolicy']['Status'] in ('ENABLED', 'ENABLING')
    conn = secret_data('fileshare-f', namespace)  # what the app reads
    assert conn['FILESHARE_ID'] == st['id'] and conn['FILESHARE_MOUNT'] == f'{conn["FILESHARE_DNS_NAME"]}:/'
    assert xr['status']['endpoint'] == {'address': conn['FILESHARE_DNS_NAME'], 'path': '/'}


def test_access_point(namespace, vpc, efs):
    apply(lookup(namespace, vpc['tag']))
    apply(fileshare(namespace, 'ap', aws={'region': 'us-east-1', 'accessPoints': {'app': {
        'posixUser': {'uid': 1000, 'gid': 1000}, 'rootDirectory': {'path': '/app'}}}}))
    xr = ready(namespace)
    ap_id = xr['status']['aws']['accessPoints']['app']['id']
    ap = efs.describe_access_points(AccessPointId=ap_id)['AccessPoints'][0]
    assert ap['PosixUser']['Uid'] == 1000 and ap['RootDirectory']['Path'] == '/app'
    assert {'Key': 'managed-by', 'Value': 'crossplane'} in ap['Tags']
    assert secret_data('fileshare-f', namespace)['FILESHARE_ACCESS_POINT_APP'] == ap_id


def test_guardrail_rejects_insecure_transport(namespace, vpc, efs):
    kubectl('label', 'namespace', namespace, f'xrd-e2e={namespace}')
    g = yaml.safe_load((EX / 'guardrail-baseline.yaml').read_text())
    g['metadata']['name'] = namespace
    g['spec']['namespaceSelector'] = {'matchLabels': {'xrd-e2e': namespace}}
    apply(g)
    try:
        wait_for(lambda: (get('guardrail.platform.zcentric.com', namespace) or {}).get('status', {}).get('valid') is True,
                 what='Guardrail valid')
        apply(lookup(namespace, vpc['tag']))
        apply(fileshare(namespace, 'bad', aws={'region': 'us-east-1', 'denyNonsecureTransport': False}))
        xr = wait_for(lambda: condition(get(XR, 'f', namespace), 'Synced').get('status') == 'False' and get(XR, 'f', namespace),
                      what='Synced=False')
        assert 'aws.denyNonsecureTransport' in condition(xr, 'Synced')['message']
        assert not json.loads(kubectl('get', 'managed', '-n', namespace, '-o', 'json'))['items']
    finally:
        kubectl('delete', 'guardrail.platform.zcentric.com', namespace, check=False)


@pytest.mark.parametrize('policy,kept', [('Retain', True), ('Delete', False)])
def test_deletion_policy(namespace, vpc, efs, policy, kept):
    apply(lookup(namespace, vpc['tag']))
    apply(fileshare(namespace, policy.lower(), deletionPolicy=policy))
    fs_id = ready(namespace)['status']['aws']['id']
    kubectl('delete', XR, 'f', '-n', namespace, '--wait', '--timeout=5m')
    if kept:
        assert file_system(efs, fs_id) is not None
        for mt in efs.describe_mount_targets(FileSystemId=fs_id)['MountTargets']:  # the emulator keeps state until restart
            efs.delete_mount_target(MountTargetId=mt['MountTargetId'])
        wait_for(lambda: not efs.describe_mount_targets(FileSystemId=fs_id)['MountTargets'], what='mount targets gone')
        efs.delete_file_system(FileSystemId=fs_id)
    else:
        wait_for(lambda: file_system(efs, fs_id) is None, what='file system deleted')


def test_schema_rejects_bad_specs(namespace):
    def rejected(obj):
        r = subprocess.run(K + ['apply', '--dry-run=server', '-f', '-'], input=json.dumps(obj), text=True, capture_output=True)
        return r.returncode != 0 and r.stderr
    bad_name = fileshare(namespace, 'x')
    bad_name['spec']['name'] = 'Bad_Name'
    assert rejected(bad_name)
    no_block = fileshare(namespace, 'ok')
    del no_block['spec']['aws']
    assert 'spec.aws is required' in rejected(no_block)
    no_region = fileshare(namespace, 'ok')
    del no_region['spec']['aws']['region']
    assert 'region' in rejected(no_region)
