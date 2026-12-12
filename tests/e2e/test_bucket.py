"""Bucket on OrbStack k8s + aws-emulator. Run: make up install && make e2e XRD=bucket"""
import json
from pathlib import Path

import pytest
import yaml
from botocore.exceptions import ClientError

from conftest import apply, condition, get, kubectl, secret_data, wait_for

pytestmark = pytest.mark.e2e
EX = Path('xrds/bucket/examples')
XR = 'bucket.platform.zcentric.com'


def bucket(ns, name, **spec):
    x = yaml.safe_load((EX / 'minimal.yaml').read_text())
    x['metadata'] = {'name': 'b', 'namespace': ns}
    x['spec'].update({'name': name, **spec})
    return x


def ready(ns):
    return wait_for(lambda: condition(get(XR, 'b', ns), 'Ready').get('status') == 'True' and get(XR, 'b', ns),
                    what=f'{ns}/b Ready')


def exists(s3, name):
    try:
        s3.head_bucket(Bucket=name)
        return True
    except ClientError:
        return False


@pytest.fixture
def guarded(namespace):
    """Baseline Guardrail scoped to this test's namespace only."""
    kubectl('label', 'namespace', namespace, f'xrd-e2e={namespace}')
    g = yaml.safe_load((EX / 'guardrail-baseline.yaml').read_text())
    g['metadata']['name'] = namespace
    g['spec']['namespaceSelector'] = {'matchLabels': {'xrd-e2e': namespace}}
    apply(g)
    wait_for(lambda: (get('guardrail.platform.zcentric.com', namespace) or {}).get('status', {}).get('valid') is True,
             what='Guardrail valid')
    yield namespace
    kubectl('delete', 'guardrail.platform.zcentric.com', namespace, check=False)


def test_minimal_ready(namespace, s3):
    apply(bucket(namespace, f'{namespace}-min'))
    xr = ready(namespace)
    assert xr['status']['arn'] == f'arn:aws:s3:::{namespace}-min'
    pab = s3.get_public_access_block(Bucket=f'{namespace}-min')['PublicAccessBlockConfiguration']
    assert all(pab.values())
    # provider IAM scopes S3 by this tag (xrds/bucket/iam/provider-policy.json), which needs ABAC on
    tags = {t['Key']: t['Value'] for t in s3.get_bucket_tagging(Bucket=f'{namespace}-min')['TagSet']}
    assert tags['managed-by'] == 'crossplane'
    assert s3.get_bucket_abac(Bucket=f'{namespace}-min')['AbacStatus']['Status'] == 'Enabled'
    conn = secret_data('bucket-b', namespace)  # what the app reads
    assert conn['BUCKET_NAME'] == f'{namespace}-min' and conn['BUCKET_URL'] == f's3://{namespace}-min'
    assert conn['BUCKET_REGION'] == 'us-east-1' and conn['BUCKET_ARN'] == xr['status']['arn']


def test_baseline_guardrail_reaches_aws(guarded, s3):
    name = f'{guarded}-g'
    apply(bucket(guarded, name))
    xr = ready(guarded)
    assert xr['status']['guardrails']['applied'] == [guarded]
    pol = wait_for(lambda: _policy(s3, name), what='bucket policy')
    assert {'denyInsecureTransport', 'denyOutdatedTLS'} <= {st.get('Sid') for st in pol['Statement']}
    assert s3.get_bucket_versioning(Bucket=name).get('Status') == 'Enabled'
    rules = s3.get_bucket_ownership_controls(Bucket=name)['OwnershipControls']['Rules']
    assert rules == [{'ObjectOwnership': 'BucketOwnerEnforced'}]
    sse = s3.get_bucket_encryption(Bucket=name)['ServerSideEncryptionConfiguration']['Rules'][0]
    assert sse['ApplyServerSideEncryptionByDefault']['SSEAlgorithm'] == 'AES256'


def test_violation_rejected(guarded, s3):
    name = f'{guarded}-bad'
    apply(bucket(guarded, name, aws={'region': 'us-east-1', 'acl': 'public-read'}))
    xr = wait_for(lambda: condition(get(XR, 'b', guarded), 'Synced').get('status') == 'False' and get(XR, 'b', guarded),
                  what='Synced=False')
    assert 'aws.acl' in condition(xr, 'Synced')['message'] and guarded in condition(xr, 'Synced')['message']
    assert not exists(s3, name)


def test_retain_keeps_bucket(namespace, s3):
    name = f'{namespace}-keep'
    apply(bucket(namespace, name))
    ready(namespace)
    kubectl('delete', XR, 'b', '-n', namespace, '--wait', '--timeout=3m')
    assert exists(s3, name)


def test_force_deletes_non_empty_bucket(namespace, s3):
    name = f'{namespace}-force'
    apply(bucket(namespace, name, deletionPolicy='Force'))
    ready(namespace)
    s3.put_object(Bucket=name, Key='x', Body=b'x')
    kubectl('delete', XR, 'b', '-n', namespace, '--wait', '--timeout=3m')
    wait_for(lambda: not exists(s3, name), what='bucket deleted')


def _policy(s3, name):
    try:
        return json.loads(s3.get_bucket_policy(Bucket=name)['Policy'])
    except ClientError:
        return None


def test_object_created_event_reaches_a_registry_queue(namespace, s3, aws):
    """Composing on the registry: a Queue XR, and a Bucket that sends object events to it."""
    sqs = aws('sqs')
    q = yaml.safe_load(Path('xrds/queue/examples/minimal.yaml').read_text())
    q['metadata'] = {'name': 'uploads', 'namespace': namespace}
    q['spec'].update({'name': f'{namespace}-uploads', 'deletionPolicy': 'Delete'})
    apply(q)
    queue = wait_for(lambda: condition(x := get('queue.platform.zcentric.com', 'uploads', namespace), 'Ready').get('status') == 'True'
                     and x, what='Queue Ready')
    arn, url = queue['status']['aws']['queueArn'], queue['status']['aws']['queueUrl']
    name = f'{namespace}-ev'
    apply(bucket(namespace, name, deletionPolicy='Force', aws={'region': 'us-east-1', 'notification': {
        'sqsNotifications': {'uploads': {'queueArn': arn, 'queueId': url, 'events': ['s3:ObjectCreated:*'],
                                         'filterSuffix': '.json'}}}}))
    ready(namespace)
    conf = wait_for(lambda: s3.get_bucket_notification_configuration(Bucket=name).get('QueueConfigurations'),
                    what='notification configuration')
    assert conf[0]['QueueArn'] == arn and conf[0]['Id'] == 'uploads'
    s3.put_object(Bucket=name, Key='skip.txt', Body=b'x')
    s3.put_object(Bucket=name, Key='a.json', Body=b'{}')

    def created():
        msgs = sqs.receive_message(QueueUrl=url, WaitTimeSeconds=2, MaxNumberOfMessages=10).get('Messages', [])
        return [r for m in msgs for r in json.loads(m['Body']).get('Records', [])]
    records = wait_for(created, timeout=60, what='ObjectCreated event')
    assert [(r['eventName'], r['s3']['object']['key']) for r in records] == [('ObjectCreated:Put', 'a.json')]
