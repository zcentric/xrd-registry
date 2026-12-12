"""Render tests for KeyLookup: AWS (stubbed KMS), GCP (patched Cloud KMS API), and Bucket/Cache encryptionKeyRef."""
from pathlib import Path

import boto3
import pytest
import yaml
from botocore.stub import Stubber

from harness import fatal, run
from registry.xrds.keylookup import aws, gcp

LOOKUP = 'registry.xrds.keylookup.KeyLookup'
API = 'platform.zcentric.com/v1alpha1'
NS = {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': 'default'}}
SETTINGS = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'xrd-registry-settings', 'namespace': 'crossplane-system'},
            'data': {'gcpProject': 'proj-1', 'awsAccountId': '000000000000', 'awsPartition': 'aws'}}
CLUSTER = [NS, SETTINGS]
KID = '1234abcd-12ab-34cd-56ef-1234567890ab'
ARN = f'arn:aws:kms:us-east-1:111122223333:key/{KID}'
ALIAS_ARN = 'arn:aws:kms:us-east-1:111122223333:alias/platform-data'
GKEY = 'projects/proj-1/locations/us-central1/keyRings/platform/cryptoKeys/data'


def example(name):
    return yaml.safe_load(Path(f'xrds/keylookup/examples/{name}.yaml').read_text())


def meta(kid=KID, **over):
    return {'KeyId': kid, 'Arn': ARN.replace(KID, kid), 'KeyManager': 'CUSTOMER', 'KeyState': 'Enabled',
            'KeyUsage': 'ENCRYPT_DECRYPT', 'KeySpec': 'SYMMETRIC_DEFAULT', 'MultiRegion': False, **over}


@pytest.fixture
def kms(monkeypatch):
    client = boto3.client('kms', region_name='us-east-1', aws_access_key_id='x', aws_secret_access_key='x')
    monkeypatch.setattr(aws, '_client', lambda service, region: client)
    with Stubber(client) as stub:
        yield stub
        stub.assert_no_pending_responses()


def aliases(stub, kid=KID):
    stub.add_response('list_aliases', {'Aliases': [{'AliasName': 'alias/platform-data', 'AliasArn': ALIAS_ARN,
                                                    'TargetKeyId': kid}]}, {'KeyId': kid})


def test_alias_publishes_the_key(kms):
    kms.add_response('describe_key', {'KeyMetadata': meta()}, {'KeyId': 'alias/platform-data'})
    aliases(kms)
    st = run(example('minimal'), LOOKUP, cluster=CLUSTER)['xr']['status']
    assert st['found'] is True and st['message'] == 'Found alias/platform-data'
    assert st['aws'] == {'keyArn': ARN, 'keyId': KID, 'aliasName': 'alias/platform-data', 'aliasArn': ALIAS_ARN,
                         'keyState': 'Enabled', 'multiRegion': False, 'region': 'us-east-1'}


def test_alias_without_prefix_and_tags_must_match(kms):
    x = example('full')
    x['spec']['aws']['alias'] = 'platform-data'
    kms.add_response('describe_key', {'KeyMetadata': meta()}, {'KeyId': 'alias/platform-data'})
    kms.add_response('list_resource_tags', {'Tags': [{'TagKey': 'purpose', 'TagValue': 'data'}]}, {'KeyId': KID})
    st = run(x, LOOKUP, cluster=CLUSTER)['xr']['status']  # owner tag missing
    assert st['found'] is False and st['message'].startswith('0 keys match alias alias/platform-data, tags')


def test_tags_only_skips_aws_managed_keys(kms):
    x = example('minimal')
    x['spec']['aws'] = {'region': 'us-east-1', 'tags': {'purpose': 'data'}}
    kms.add_response('list_keys', {'Keys': [{'KeyId': KID}, {'KeyId': 'aws-s3'}]})
    kms.add_response('describe_key', {'KeyMetadata': meta()}, {'KeyId': KID})
    kms.add_response('describe_key', {'KeyMetadata': meta('aws-s3', KeyManager='AWS')}, {'KeyId': 'aws-s3'})
    kms.add_response('list_resource_tags', {'Tags': [{'TagKey': 'purpose', 'TagValue': 'data'}]}, {'KeyId': KID})
    aliases(kms)
    assert run(x, LOOKUP, cluster=CLUSTER)['xr']['status']['aws']['keyArn'] == ARN


@pytest.mark.parametrize('over,why', [({'KeyState': 'PendingDeletion'}, 'its state is PendingDeletion'),
                                      ({'KeyManager': 'AWS'}, 'AWS-managed'),
                                      ({'KeySpec': 'RSA_2048', 'KeyUsage': 'SIGN_VERIFY'}, 'its usage is SIGN_VERIFY')])
def test_unusable_key_not_found(kms, over, why):
    kms.add_response('describe_key', {'KeyMetadata': meta(**over)}, {'KeyId': 'alias/platform-data'})
    st = run(example('minimal'), LOOKUP, cluster=CLUSTER)['xr']['status']
    assert st['found'] is False and why in st['message'] and st['aws'] == {}


def test_missing_alias_and_mismatched_key_id(kms):
    kms.add_client_error('describe_key', 'NotFoundException', 'no such alias')
    st = run(example('minimal'), LOOKUP, cluster=CLUSTER)['xr']['status']
    assert st['found'] is False and st['message'].startswith('0 keys match alias alias/platform-data in us-east-1')
    x = example('minimal')
    x['spec']['aws']['keyId'] = 'other'
    kms.add_response('describe_key', {'KeyMetadata': meta('other')}, {'KeyId': 'other'})
    kms.add_response('describe_key', {'KeyMetadata': meta()}, {'KeyId': 'alias/platform-data'})
    assert run(x, LOOKUP, cluster=CLUSTER)['xr']['status']['found'] is False  # keyId and alias name different keys


def test_rate_limit_republishes_unchanged(kms):
    kms.add_response('describe_key', {'KeyMetadata': meta()}, {'KeyId': 'alias/platform-data'})
    aliases(kms)
    first = run(example('minimal'), LOOKUP, cluster=CLUSTER)['xr']['status']
    again = run({**example('minimal'), 'status': first}, LOOKUP, cluster=CLUSTER)['xr']['status']  # no stub: no call
    for key in ('found', 'message', 'lastChecked', 'query', 'aws'):
        assert again[key] == first[key]


@pytest.fixture
def cloudkms(monkeypatch):
    calls, answers = [], {}
    monkeypatch.setattr(gcp, '_get', lambda url, params=None, scope=None: calls.append(url) or answers.get(url))
    return calls, answers


def test_gcp_key_by_path(cloudkms):
    calls, answers = cloudkms
    answers[f'{gcp.KMS}/{GKEY}'] = {'name': GKEY, 'purpose': 'ENCRYPT_DECRYPT',
                                    'primary': {'state': 'ENABLED', 'protectionLevel': 'SOFTWARE'},
                                    'versionTemplate': {'protectionLevel': 'HSM'}}
    st = run(example('gcp'), LOOKUP, cluster=CLUSTER)['xr']['status']
    assert st['found'] is True and st['gcp'] == {'keyName': GKEY, 'keyRing': 'platform', 'location': 'us-central1',
                                                 'projectId': 'proj-1', 'primaryVersionState': 'ENABLED',
                                                 'protectionLevel': 'HSM'}
    answers[f'{gcp.KMS}/{GKEY}']['primary']['state'] = 'DISABLED'
    x = {**example('gcp'), 'status': {**st, 'lastChecked': '2000-01-01T00:00:00Z'}}
    st = run(x, LOOKUP, cluster=CLUSTER)['xr']['status']
    assert st['found'] is False and 'primary version is DISABLED' in st['message']


def test_gcp_missing_key(cloudkms):
    st = run(example('gcp'), LOOKUP, cluster=CLUSTER)['xr']['status']
    assert st['found'] is False and st['message'] == f'0 keys at {GKEY}; need exactly one'


# --- consumers: Bucket and Cache spec.encryptionKeyRef ------------------------------------------

def lookup(name='platform-key', ready=True, **status):
    return {'apiVersion': API, 'kind': 'KeyLookup', 'metadata': {'name': name, 'namespace': 'default'},
            'status': {'conditions': [{'type': 'Ready', 'status': 'True' if ready else 'False'}],
                       'message': f'Found alias/platform-data' if ready else '0 keys match alias alias/platform-data',
                       **status}}


AWS_KEY = {'aws': {'keyArn': ARN, 'aliasArn': ALIAS_ARN}}


def bucket(**spec):
    x = yaml.safe_load(Path('xrds/bucket/examples/minimal.yaml').read_text())
    x['spec'].update(spec)
    return x


def test_bucket_uses_the_looked_up_key():
    import test_bucket_render as b
    out = b.render(bucket(encryptionKeyRef={'name': 'platform-key'}), cluster=b.CLUSTER + [lookup(**AWS_KEY)])
    assert not fatal(out), fatal(out)
    rule = b.fp(out, 'sse')['rule'][0]['applyServerSideEncryptionByDefault']
    assert rule == {'sseAlgorithm': 'aws:kms', 'kmsMasterKeyId': ARN}


def test_ref_and_locked_key_must_agree():
    import test_bucket_render as b
    g = yaml.safe_load(Path('xrds/bucket/examples/guardrail-baseline.yaml').read_text())
    g['spec']['locked']['encryptionKey'] = {'aws': ALIAS_ARN}  # same key, by alias: fine
    out = b.render(bucket(encryptionKeyRef={'name': 'platform-key'}), cluster=b.CLUSTER + [g, lookup(**AWS_KEY)])
    assert not fatal(out), fatal(out)
    g['spec']['locked']['encryptionKey'] = {'aws': ARN.replace('1234abcd', 'ffffffff')}
    msg = fatal(b.render(bucket(encryptionKeyRef={'name': 'platform-key'}), cluster=b.CLUSTER + [g, lookup(**AWS_KEY)]))
    assert 'spec.encryptionKeyRef: KeyLookup platform-key finds' in msg[0], msg


def test_lookup_not_ready_waits_and_keeps_live_resources():
    import test_cache_render as c
    x = c.xr(encryptionKeyRef={'name': 'platform-key'})
    first = c.run(x, c.CACHE, cluster=c.CLUSTER + [lookup(ready=False)])
    assert not fatal(first) and first['resources'] == {}
    assert first['xr']['status']['message'] == 'Waiting for KeyLookup platform-key: 0 keys match alias alias/platform-data'
    live = c.render(x, cluster=c.CLUSTER + [lookup(**AWS_KEY)])
    assert c.fp(live, 'replication-group')['kmsKeyId'] == ARN
    again = c.run(x, c.CACHE, observed=c.live(live), cluster=c.CLUSTER + [lookup(ready=False)])
    assert set(again['resources']) == set(live['resources'])  # nothing dropped while the lookup is down


def test_cache_on_gcp_uses_the_gcp_key_and_rejects_an_aws_lookup():
    import test_cache_gcp_render as g
    gk = lookup(gcp={'keyName': GKEY})
    fp = g.only(g.render(g.xr({}, encryptionKeyRef={'name': 'platform-key'}), cluster=g.CLUSTER + [gk]))
    assert fp['spec']['forProvider']['customerManagedKey'] == GKEY
    msg = fatal(g.render(g.xr({}, encryptionKeyRef={'name': 'platform-key'}), cluster=g.CLUSTER + [lookup(**AWS_KEY)]))
    assert 'has no gcp key (is it a provider: gcp lookup?)' in msg[0], msg


def test_a_crash_in_compose_is_reported_not_hidden(monkeypatch):
    """The harness stops at a fatal result like Crossplane does; it used to re-run and end on a clean early pass."""
    def boom(s):
        raise KeyError('keyId')
    monkeypatch.setattr(aws, 'lookup', boom)
    out = run(example('minimal'), LOOKUP, cluster=CLUSTER)
    assert fatal(out) == ["Compose exception: 'keyId'"]


def test_no_rejection_before_requirements_are_supplied():
    """A verdict on the first pass would miss Guardrails and settings, and Crossplane would never send them."""
    import test_bucket_render as b
    x = bucket()
    x['spec']['aws'].update(isDirectoryBucket=True, availabilityZoneId='use1-az4')
    assert not fatal(run(x, b.BUCKET, cluster=b.CLUSTER))  # awsAccountId arrives with the settings, on the 2nd pass
    no_settings = [b.NS]
    assert 'needs the registry AWS account id' in fatal(run(x, b.BUCKET, cluster=no_settings))[0]
