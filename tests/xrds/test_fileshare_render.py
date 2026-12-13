"""Render tests for FileShare: AWS EFS, GCP Filestore. Guardrail engine itself: tests/core."""
import base64
import copy
import json
from pathlib import Path

import yaml

from harness import fatal, run

FS = 'registry.xrds.fileshare.FileShare'
EX = Path('xrds/fileshare/examples')
NS = {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': 'default'}}
SETTINGS = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'xrd-registry-settings', 'namespace': 'crossplane-system'},
            'data': {'gcpProject': 'proj-1'}}
NET = {'apiVersion': 'platform.zcentric.com/v1alpha1', 'kind': 'NetworkLookup', 'metadata': {'name': 'main', 'namespace': 'default'},
       'status': {'conditions': [{'type': 'Ready', 'status': 'True'}],
                  'aws': {'vpcId': 'vpc-1', 'privateSubnets': ['subnet-p1', 'subnet-p2'], 'intraSubnets': ['subnet-i1']},
                  'gcp': {'networkId': 'projects/proj-1/global/networks/main', 'networkName': 'main', 'projectId': 'proj-1'}}}
CLUSTER = [NS, SETTINGS, NET]
KEY = 'arn:aws:kms:us-east-1:111122223333:key/abcd'
RETAIN = ['Observe', 'Create', 'Update', 'LateInitialize']
AT = {'arn': 'arn:aws:elasticfilesystem:us-east-1:111122223333:file-system/fs-1', 'dnsName': 'fs-1.efs.us-east-1.amazonaws.com',
      'networks': [{'ipAddresses': ['10.0.0.2']}]}


def example(name):
    return yaml.safe_load((EX / f'{name}.yaml').read_text())


def xr(ex='minimal', cloud=None, **spec):
    x = example(ex)
    x['spec'].update(spec)
    if cloud:
        p = x['spec']['provider']
        x['spec'][p] = {**x['spec'][p], **cloud}
    return x


def live(out):
    obs = {}
    for k, v in out['resources'].items():
        v = copy.deepcopy(v)
        if 'spec' in v:
            v['status'] = {'atProvider': {**AT, 'id': f'id-{k}'}}
        obs[k] = v
    return obs


def render(x, cluster=CLUSTER, rounds=3, observed=None):
    """Render like successive reconciles: each round observes what the previous one desired."""
    out = run(x, FS, cluster=cluster, observed=observed)
    for _ in range(rounds - 1):
        if fatal(out):
            break
        out = run(x, FS, observed=live(out), cluster=cluster)
    return out


def fp(out, key):
    return out['resources'][key]['spec']['forProvider']


def ok(out):
    assert not fatal(out), fatal(out)
    return out


def secret(out):
    return {k: base64.b64decode(v).decode() for k, v in out['resources']['connection-secret']['data'].items()}


# --- AWS EFS ------------------------------------------------------------------------------------------------------

def test_aws_first_pass_waits_for_the_file_system():
    out = ok(run(xr(), FS, cluster=CLUSTER))
    # dependants wait for the file system id / ARN, the rule for the group's id
    assert set(out['resources']) == {'file-system', 'security-group'}


def test_aws_minimal():
    out = ok(render(xr()))
    fs = fp(out, 'file-system')
    assert fs['encrypted'] is True and fs['region'] == 'us-east-1' and fs['tags']['Name'] == 'example-shared'
    assert 'kmsKeyId' not in fs and 'lifecyclePolicy' not in fs
    sg = fp(out, 'security-group')
    assert sg['vpcId'] == 'vpc-1' and sg['name'] == 'example-shared' and sg['revokeRulesOnDelete'] is True
    rule = fp(out, 'sg-ingress-vpc')
    assert rule == {'region': 'us-east-1', 'cidrIpv4': '10.0.0.0/16', 'ipProtocol': 'tcp', 'fromPort': 2049, 'toPort': 2049,
                    'securityGroupId': 'id-security-group', 'tags': rule['tags']}
    for subnet in ('subnet-p1', 'subnet-p2'):
        mt = fp(out, f'mount-target-{subnet}')
        assert mt['subnetId'] == subnet and mt['fileSystemId'] == 'id-file-system'
        assert mt['securityGroups'] == ['id-security-group']
        assert 'tags' not in mt  # mount targets can't be tagged
    assert fp(out, 'backup-policy') == {'region': 'us-east-1', 'backupPolicy': {'status': 'ENABLED'},
                                        'fileSystemId': 'id-file-system'}
    assert 'replication-configuration' not in out['resources']
    pol = json.loads(fp(out, 'file-system-policy')['policy'])
    assert [s['Sid'] for s in pol['Statement']] == ['NonSecureTransport', 'NonSecureTransportAccessedViaMountTarget']
    assert pol['Statement'][0]['Condition'] == {'Bool': {'aws:SecureTransport': 'false'}}
    assert pol['Statement'][0]['Resource'] == AT['arn']


def test_aws_connection_secret_and_status():
    out = ok(render(xr()))
    assert out['resources']['connection-secret']['metadata']['name'] == 'fileshare-shared'
    assert secret(out) == {'FILESHARE_ID': 'id-file-system', 'FILESHARE_DNS_NAME': AT['dnsName'],
                           'FILESHARE_MOUNT': AT['dnsName'] + ':/', 'FILESHARE_REGION': 'us-east-1'}
    st = out['xr']['status']
    assert st['endpoint'] == {'address': AT['dnsName'], 'path': '/'}
    assert st['aws']['arn'] == AT['arn'] and st['aws']['securityGroupId'] == 'id-security-group'
    assert set(st['aws']['mountTargets']) == {'subnet-p1', 'subnet-p2'}


def test_aws_full_example():
    out = ok(render(xr('full')))
    fs = fp(out, 'file-system')
    assert fs['kmsKeyId'] == 'arn:aws:kms:us-east-1:111122223333:key/1234abcd-12ab-34cd-56ef-1234567890ab'
    assert fs['throughputMode'] == 'elastic' and fs['protection'] == {'replicationOverwrite': 'ENABLED'}
    assert fs['lifecyclePolicy'] == [{'transitionToIa': 'AFTER_30_DAYS'}, {'transitionToPrimaryStorageClass': 'AFTER_1_ACCESS'}]
    assert fs['tags']['team'] == 'media'
    ap = fp(out, 'access-point-uploads')
    assert ap['posixUser'] == {'uid': 1000, 'gid': 1000} and ap['rootDirectory']['path'] == '/uploads'
    assert ap['tags']['Name'] == 'uploads' and ap['fileSystemId'] == 'id-file-system'
    pol = json.loads(fp(out, 'file-system-policy')['policy'])
    apps = pol['Statement'][0]
    assert apps['Sid'] == 'apps' and apps['Principal'] == {'AWS': 'arn:aws:iam::111122223333:role/media-app'}
    assert apps['Resource'] == AT['arn']
    assert secret(out)['FILESHARE_ACCESS_POINT_UPLOADS'] == 'id-access-point-uploads'
    assert out['xr']['status']['aws']['accessPoints']['uploads']['id'] == 'id-access-point-uploads'


def test_aws_explicit_mount_targets_and_tier():
    out = ok(render(xr(networkRef={'name': 'main', 'subnets': 'intra'})))
    assert [k for k in out['resources'] if k.startswith('mount-target-')] == ['mount-target-subnet-i1']
    out = ok(render(xr(cloud={'mountTargets': {'a': {'subnetId': 'subnet-x', 'securityGroups': ['sg-extra']}}})))
    assert fp(out, 'mount-target-a')['securityGroups'] == ['id-security-group', 'sg-extra']
    assert not [k for k in out['resources'] if k.startswith('mount-target-subnet')]
    # without a security group the mount target keeps only the consumer's groups
    out = ok(render(xr(cloud={'createSecurityGroup': False, 'mountTargets': {'a': {'subnetId': 'subnet-x', 'securityGroups': ['sg-extra']}}})))
    assert fp(out, 'mount-target-a')['securityGroups'] == ['sg-extra'] and 'security-group' not in out['resources']


def test_aws_no_network_no_mount_targets_no_security_group():
    x = xr()
    del x['spec']['networkRef']
    out = ok(render(x))
    assert 'security-group' not in out['resources'] and not [k for k in out['resources'] if k.startswith('mount-target')]


def test_aws_policy_options():
    out = ok(render(xr(cloud={'denyNonsecureTransportViaMountTarget': False,
                              'overridePolicyDocuments': [json.dumps({'Statement': [
                                  {'Sid': 'NonSecureTransport', 'Effect': 'Deny', 'Action': '*', 'Resource': '*'}]})]})))
    pol = json.loads(fp(out, 'file-system-policy')['policy'])
    assert pol['Statement'] == [{'Sid': 'NonSecureTransport', 'Effect': 'Deny', 'Action': '*', 'Resource': '*'}]
    out = ok(render(xr(cloud={'denyNonsecureTransport': False, 'denyNonsecureTransportViaMountTarget': False})))
    assert 'file-system-policy' not in out['resources']  # an empty document is rejected by EFS
    assert 'file-system-policy' not in ok(render(xr(cloud={'attachPolicy': False})))['resources']


def test_aws_backup_and_replication():
    out = ok(render(xr(cloud={'enableBackupPolicy': False, 'createReplicationConfiguration': True,
                              'replicationConfigurationDestination': {'region': 'us-west-2'}})))
    assert fp(out, 'backup-policy')['backupPolicy'] == {'status': 'DISABLED'}
    rep = fp(out, 'replication-configuration')
    assert rep['destination'] == {'region': 'us-west-2'} and rep['sourceFileSystemId'] == 'id-file-system'
    assert 'backup-policy' not in ok(render(xr(cloud={'createBackupPolicy': False})))['resources']


def test_aws_rejections():
    assert 'replicationConfigurationDestination' in fatal(render(xr(cloud={'createReplicationConfiguration': True})))[0]
    assert 'provisionedThroughputInMibps' in fatal(render(xr(cloud={'throughputMode': 'provisioned'})))[0]
    assert 'encrypted' in fatal(render(xr(cloud={'kmsKeyArn': KEY, 'encrypted': False})))[0]
    assert 'mountTargets' in fatal(render(xr(cloud={'availabilityZoneName': 'us-east-1a'})))[0]
    assert 'no public subnets' in fatal(render(xr(networkRef={'name': 'main', 'subnets': 'public'})))[0]


def test_aws_encryption_key_root_field():
    fs = fp(ok(render(xr(encryptionKey={'aws': KEY}))), 'file-system')
    assert fs['kmsKeyId'] == KEY and fs['encrypted'] is True
    assert 'us-west-2' in fatal(render(xr(encryptionKey={'aws': KEY.replace('us-east-1', 'us-west-2')})))[0]
    # a consumer cloud field wins over the root field
    other = 'arn:aws:kms:us-east-1:111122223333:key/other'
    assert fp(ok(render(xr(encryptionKey={'aws': KEY}, cloud={'kmsKeyArn': other}))), 'file-system')['kmsKeyId'] == other


def test_aws_deletion_policies():
    for policy, mp in (('Retain', RETAIN), ('Delete', ['*']), ('Force', ['*'])):
        out = ok(render(xr(deletionPolicy=policy)))
        for key, r in out['resources'].items():
            if key != 'connection-secret':
                assert r['spec']['managementPolicies'] == mp, (policy, key)
    assert ok(render(xr()))['resources']['file-system']['spec']['managementPolicies'] == RETAIN  # unset → Retain


def test_baseline_guardrail_aws():
    g = example('guardrail-baseline')
    out = ok(render(xr(), cluster=CLUSTER + [g]))
    assert fp(out, 'file-system')['encrypted'] is True and fp(out, 'backup-policy')['backupPolicy']['status'] == 'ENABLED'
    assert out['resources']['file-system']['spec']['managementPolicies'] == RETAIN
    assert 'denyNonsecureTransport' in fatal(render(xr(cloud={'denyNonsecureTransport': False}), cluster=CLUSTER + [g]))[0]
    assert 'encrypted' in fatal(render(xr(cloud={'encrypted': False}), cluster=CLUSTER + [g]))[0]
    assert fatal(render(xr(deletionPolicy='Force'), cluster=CLUSTER + [g]))
    # a consumer value wins over a Guardrail default
    out = ok(render(xr(cloud={'enableBackupPolicy': False}), cluster=CLUSTER + [g]))
    assert fp(out, 'backup-policy')['backupPolicy']['status'] == 'DISABLED'


def test_org_tags_win_and_reserved_rejected():
    out = ok(render(xr(tags={'team': 'a'})))
    for key in ('file-system', 'security-group', 'sg-ingress-vpc'):
        assert fp(out, key)['tags'] == {**fp(out, key)['tags'], 'team': 'a', 'managed-by': 'crossplane',
                                        'xr-namespace': 'default', 'xr-name': 'shared'}
    assert fatal(render(xr(tags={'managed-by': 'me'})))


def test_dependency_missing_on_create_and_lost_on_live_xr():
    first = run(xr(), FS, cluster=[NS, SETTINGS])
    assert not fatal(first) and first['resources'] == {}
    assert 'Waiting for NetworkLookup main' in first['xr']['status']['message']
    out = ok(render(xr()))
    x = {**xr(), 'status': out['xr']['status']}  # the live XR, as Crossplane stored it
    lost = run(x, FS, observed=live(out), cluster=[NS, SETTINGS])
    assert set(lost['resources']) == set(out['resources'])
    assert lost['xr']['status']['endpoint'] == out['xr']['status']['endpoint']  # last-known endpoint stays


def test_schema_rules():
    d = yaml.safe_load(Path('xrds/fileshare/definition.yaml').read_text())
    spec = d['spec']['versions'][0]['schema']['openAPIV3Schema']['properties']['spec']
    rules = [r['rule'] for r in spec['x-kubernetes-validations']]
    assert "self.provider != 'aws' || has(self.aws)" in rules and "self.provider != 'gcp' || has(self.gcp)" in rules
    assert spec['properties']['name']['pattern'] == '^[a-z0-9]([a-z0-9-]{1,61}[a-z0-9])$'
    assert 'default' not in spec['properties']['deletionPolicy']

    def defaults(node):  # no schema defaults anywhere: Guardrail defaults must see unset as unset
        if isinstance(node, dict):
            return ('default' in node and not isinstance(node['default'], dict)) or any(defaults(v) for v in node.values())
        return isinstance(node, list) and any(defaults(v) for v in node)
    assert not defaults(spec)


# --- GCP Filestore ------------------------------------------------------------------------------------------------

def test_gcp_minimal():
    out = ok(render(xr('gcp-minimal')))
    inst = out['resources']['instance']
    assert inst['metadata']['annotations']['crossplane.io/external-name'] == 'example-shared'
    f = inst['spec']['forProvider']
    assert f['project'] == 'proj-1' and f['location'] == 'us-central1' and f['tier'] == 'REGIONAL' and f['protocol'] == 'NFS_V3'
    assert f['fileShares'] == {'capacityGb': 1024, 'name': 'vol1'}
    assert f['networks'] == [{'network': 'main', 'modes': ['MODE_IPV4'], 'connectMode': 'DIRECT_PEERING'}]
    assert f['deletionProtectionEnabled'] is True and f['labels']['managed-by'] == 'crossplane'
    assert inst['spec']['managementPolicies'] == RETAIN
    assert secret(out) == {'FILESHARE_ID': 'id-instance', 'FILESHARE_IP': '10.0.0.2', 'FILESHARE_SHARE_NAME': 'vol1',
                           'FILESHARE_MOUNT': '10.0.0.2:/vol1', 'FILESHARE_LOCATION': 'us-central1'}
    assert out['xr']['status']['endpoint'] == {'address': '10.0.0.2', 'path': '/vol1'}
    assert out['xr']['status']['gcp']['mountPoint'] == '10.0.0.2:/vol1'


def test_gcp_full():
    out = ok(render(xr('gcp-full')))
    f = fp(out, 'instance')
    assert f['tier'] == 'ZONAL' and f['location'] == 'us-central1-a' and f['protocol'] == 'NFS_V4_1'
    assert f['kmsKeyName'] == 'projects/my-project/locations/us-central1/keyRings/platform/cryptoKeys/fileshares'
    assert f['fileShares']['capacityGb'] == 2560 and f['fileShares']['name'] == 'media'
    assert f['fileShares']['nfsExportOptions'][0]['squashMode'] == 'ROOT_SQUASH'
    assert f['networks'][0]['connectMode'] == 'PRIVATE_SERVICE_ACCESS'
    assert f['performanceConfig'] == {'iopsPerTb': {'maxIopsPerTb': 17000}}
    assert f['deletionProtectionEnabled'] is False and f['labels']['team'] == 'media'
    assert out['resources']['instance']['spec']['managementPolicies'] == ['*']


def test_gcp_network_and_key_rules():
    shared = copy.deepcopy(NET)
    shared['status']['gcp']['projectId'] = 'host-proj'
    f = fp(ok(render(xr('gcp-minimal'), cluster=[NS, SETTINGS, shared])), 'instance')
    assert f['networks'][0]['network'] == 'projects/proj-1/global/networks/main'  # Shared VPC: full id
    assert fp(ok(render(xr('gcp-minimal', cloud={'network': 'other'}))), 'instance')['networks'][0]['network'] == 'other'
    key = 'projects/p/locations/us-east1/keyRings/r/cryptoKeys/k'
    assert 'us-east1' in fatal(render(xr('gcp-minimal', encryptionKey={'gcp': key})))[0]
    ok_key = key.replace('us-east1', 'us-central1')
    zonal = xr('gcp-minimal', encryptionKey={'gcp': ok_key}, cloud={'location': 'us-central1-b', 'tier': 'ZONAL'})
    assert fp(ok(render(zonal)), 'instance')['kmsKeyName'] == ok_key  # a zone's region matches the key's


def test_gcp_deletion_protection():
    f = fp(ok(render(xr('gcp-minimal', cloud={'deletionProtectionReason': 'shared data'}))), 'instance')
    assert f['deletionProtectionEnabled'] is True and f['deletionProtectionReason'] == 'shared data'
    f = fp(ok(render(xr('gcp-minimal', deletionPolicy='Force', cloud={'deletionProtectionReason': 'x'}))), 'instance')
    assert f['deletionProtectionEnabled'] is False and 'deletionProtectionReason' not in f
    assert 'deletionProtectionEnabled' in fatal(render(xr('gcp-minimal', deletionPolicy='Delete',
                                                          cloud={'deletionProtectionEnabled': True})))[0]
    assert 'deletionProtectionEnabled' in fatal(render(xr('gcp-minimal', cloud={'deletionProtectionEnabled': False})))[0]


def test_gcp_dependency_missing_and_baseline():
    first = run(xr('gcp-minimal'), FS, cluster=[NS, SETTINGS])
    assert first['resources'] == {} and 'Waiting for NetworkLookup main' in first['xr']['status']['message']
    g = example('guardrail-baseline')
    assert fp(ok(render(xr('gcp-minimal'), cluster=CLUSTER + [g])), 'instance')['deletionProtectionEnabled'] is True
