"""Queue (aws) on OrbStack k8s + aws-emulator. Run: make up install && make e2e XRD=queue"""
import json
from pathlib import Path

import pytest
import yaml
from botocore.exceptions import ClientError

from conftest import apply, condition, get, kubectl, secret_data, wait_for

pytestmark = pytest.mark.e2e
EX = Path('xrds/queue/examples')
XR = 'queue.platform.zcentric.com'


def queue(ns, name, **spec):
    x = yaml.safe_load((EX / 'minimal.yaml').read_text())
    x['metadata'] = {'name': 'q', 'namespace': ns}
    x['spec'].update({'name': name, **spec})
    return x


def ready(ns):
    return wait_for(lambda: condition(get(XR, 'q', ns), 'Ready').get('status') == 'True' and get(XR, 'q', ns),
                    what=f'{ns}/q Ready')


@pytest.fixture(scope='module')
def sqs(aws):
    return aws('sqs')


def url(sqs, name):
    try:
        return sqs.get_queue_url(QueueName=name)['QueueUrl']
    except ClientError:
        return None


def attrs(sqs, name):
    return sqs.get_queue_attributes(QueueUrl=url(sqs, name), AttributeNames=['All'])['Attributes']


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


def test_minimal_ready(namespace, sqs):
    name = f'{namespace}-min'
    apply(queue(namespace, name, deletionPolicy='Delete'))  # Retain is test_retain_keeps_queue's
    xr = ready(namespace)
    a = attrs(sqs, name)
    assert a['SqsManagedSseEnabled'] == 'true' and xr['status']['aws']['queueArn'] == a['QueueArn']
    # provider IAM scopes SQS by this tag (xrds/queue/iam/provider-policy.json)
    assert sqs.list_queue_tags(QueueUrl=url(sqs, name))['Tags']['managed-by'] == 'crossplane'
    conn = secret_data('queue-q', namespace)  # what the app reads
    assert conn['QUEUE_SEND'] == conn['QUEUE_RECEIVE'] == conn['QUEUE_URL'] == xr['status']['aws']['queueUrl']
    assert conn['QUEUE_NAME'] == name and conn['QUEUE_ARN'] == a['QueueArn']


def test_fifo_dead_letter_queue_and_policy(namespace, sqs):
    name = f'{namespace}-f'
    apply(queue(namespace, name, fifo=True, deadLetterQueue=True, maxReceiveCount=3, visibilityTimeoutSeconds=45,
                deletionPolicy='Delete',
                aws={'region': 'us-east-1', 'contentBasedDeduplication': True, 'createQueuePolicy': True,
                     'queuePolicyStatements': {'own': {'sid': 'OwnAccount', 'actions': ['sqs:SendMessage'],
                                                       'principals': [{'type': 'AWS', 'identifiers': ['000000000000']}]}}}))
    ready(namespace)
    a = wait_for(lambda: (x := attrs(sqs, f'{name}.fifo')).get('RedrivePolicy') and x.get('Policy') and x,
                 what='redrive + queue policy')
    dlq = attrs(sqs, f'{name}-dlq.fifo')
    assert a['FifoQueue'] == 'true' and a['VisibilityTimeout'] == '45' and dlq['VisibilityTimeout'] == '45'
    assert json.loads(a['RedrivePolicy']) == {'deadLetterTargetArn': dlq['QueueArn'], 'maxReceiveCount': 3}
    assert [s['Sid'] for s in json.loads(a['Policy'])['Statement']] == ['OwnAccount']
    allow = json.loads(wait_for(lambda: attrs(sqs, f'{name}-dlq.fifo').get('RedriveAllowPolicy'), what='redrive allow'))
    assert allow == {'redrivePermission': 'byQueue', 'sourceQueueArns': [a['QueueArn']]}
    assert secret_data('queue-q', namespace)['QUEUE_DLQ_ARN'] == dlq['QueueArn']
    kubectl('delete', XR, 'q', '-n', namespace, '--wait', '--timeout=3m')
    wait_for(lambda: not url(sqs, f'{name}.fifo') and not url(sqs, f'{name}-dlq.fifo'), what='queues deleted')


def test_baseline_guardrail_reaches_aws(guarded, sqs):
    name = f'{guarded}-g'
    apply(queue(guarded, name, deletionPolicy='Delete'))
    xr = ready(guarded)
    assert xr['status']['guardrails']['applied'] == [guarded]
    a = wait_for(lambda: (x := attrs(sqs, name)).get('RedrivePolicy') and x, what='redrive policy')
    assert json.loads(a['RedrivePolicy'])['maxReceiveCount'] == 5
    assert attrs(sqs, f'{name}-dlq')['MessageRetentionPeriod'] == '1209600'


def test_violation_rejected(guarded, sqs):
    name = f'{guarded}-bad'
    apply(queue(guarded, name, aws={'region': 'us-east-1', 'sqsManagedSseEnabled': False}))
    xr = wait_for(lambda: condition(get(XR, 'q', guarded), 'Synced').get('status') == 'False' and get(XR, 'q', guarded),
                  what='Synced=False')
    assert 'sqsManagedSseEnabled' in condition(xr, 'Synced')['message'] and guarded in condition(xr, 'Synced')['message']
    assert not url(sqs, name)


def test_retain_keeps_queue(namespace, sqs):
    name = f'{namespace}-keep'
    apply(queue(namespace, name))
    ready(namespace)
    kubectl('delete', XR, 'q', '-n', namespace, '--wait', '--timeout=3m')
    assert url(sqs, name)
    sqs.delete_queue(QueueUrl=url(sqs, name))  # the emulator keeps state until restart
