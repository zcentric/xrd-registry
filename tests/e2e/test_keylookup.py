"""KeyLookup on OrbStack k8s + aws-emulator, and a Bucket using it. Run: make up install && make e2e XRD=keylookup"""
import uuid
from pathlib import Path

import pytest
import yaml

from conftest import apply, condition, get, wait_for

pytestmark = pytest.mark.e2e
LOOKUP = 'keylookup.platform.zcentric.com'


@pytest.fixture
def kms(aws):
    return aws('kms')


@pytest.fixture
def alias(kms, namespace):
    """A fresh alias per run (emulator state outlives the test), deleted afterwards."""
    name = f'alias/{namespace}-{uuid.uuid4().hex[:8]}'
    yield name
    try:
        kms.delete_alias(AliasName=name)
    except kms.exceptions.NotFoundException:
        pass


def key(kms, alias):
    kid = kms.create_key(Description='e2e', KeyUsage='ENCRYPT_DECRYPT')['KeyMetadata']['KeyId']
    kms.create_alias(AliasName=alias, TargetKeyId=kid)
    return kms.describe_key(KeyId=kid)['KeyMetadata']


def lookup(ns, alias):
    x = yaml.safe_load(Path('xrds/keylookup/examples/minimal.yaml').read_text())
    x['metadata']['namespace'] = ns
    x['spec']['aws']['alias'] = alias
    return x


def status(ns):
    return wait_for(lambda: (get(LOOKUP, 'platform-key', ns) or {}).get('status', {}).get('lastChecked')
                    and get(LOOKUP, 'platform-key', ns)['status'], what='lookup checked')


def test_finds_the_key_and_a_bucket_uses_it(namespace, kms, s3, alias):
    meta = key(kms, alias)
    apply(lookup(namespace, alias))
    st = status(namespace)
    assert st['found'] is True and st['aws']['keyArn'] == meta['Arn'] and st['aws']['aliasName'] == alias

    b = yaml.safe_load(Path('xrds/bucket/examples/minimal.yaml').read_text())
    b['metadata'] = {'name': 'b', 'namespace': namespace}
    b['spec'].update(name=f'{namespace}-kms', deletionPolicy='Delete', encryptionKeyRef={'name': 'platform-key'})
    apply(b)
    wait_for(lambda: condition(get('bucket.platform.zcentric.com', 'b', namespace), 'Ready').get('status') == 'True',
             what='bucket Ready')
    rule = s3.get_bucket_encryption(Bucket=f'{namespace}-kms')['ServerSideEncryptionConfiguration']['Rules'][0]
    assert rule['ApplyServerSideEncryptionByDefault'] == {'SSEAlgorithm': 'aws:kms', 'KMSMasterKeyID': meta['Arn']}


def test_key_pending_deletion_is_not_found(namespace, kms, alias):
    meta = key(kms, alias)
    kms.schedule_key_deletion(KeyId=meta['KeyId'], PendingWindowInDays=7)
    apply(lookup(namespace, alias))
    st = status(namespace)
    assert st['found'] is False and 'PendingDeletion' in st['message']
    assert condition(get(LOOKUP, 'platform-key', namespace), 'Ready').get('status') != 'True'
