"""Topic (aws) on OrbStack k8s + aws-emulator. Run: make up install && make e2e XRD=topic"""
import json
import subprocess
from pathlib import Path

import pytest
import yaml
from botocore.exceptions import ClientError

from conftest import K, apply, condition, get, kubectl, secret_data, wait_for

pytestmark = pytest.mark.e2e
EX = Path('xrds/topic/examples')
XR = 'topic.platform.zcentric.com'
ACCOUNT = '000000000000'  # aws-emulator's account


def topic(ns, name, **spec):
    x = yaml.safe_load((EX / 'minimal.yaml').read_text())
    x['metadata'] = {'name': 't', 'namespace': ns}
    x['spec'].update({'name': name, **spec})
    return x


def arn(name):
    return f'arn:aws:sns:us-east-1:{ACCOUNT}:{name}'


def ready(ns, kind=XR, name='t'):
    return wait_for(lambda: condition(get(kind, name, ns), 'Ready').get('status') == 'True' and get(kind, name, ns),
                    what=f'{ns}/{name} Ready')


@pytest.fixture(scope='module')
def sns(aws):
    return aws('sns')


def attrs(sns, name):
    try:
        return sns.get_topic_attributes(TopicArn=arn(name))['Attributes']
    except ClientError:
        return None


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


def test_minimal_ready_with_default_policy(namespace, sns):
    name = f'{namespace}-min'
    apply(topic(namespace, name, deletionPolicy='Delete'))
    xr = ready(namespace)
    assert xr['status']['aws']['topicArn'] == arn(name)
    # provider IAM scopes SNS by this tag (xrds/topic/iam/provider-policy.json)
    tags = {t['Key']: t['Value'] for t in sns.list_tags_for_resource(ResourceArn=arn(name))['Tags']}
    assert tags['managed-by'] == 'crossplane'
    pol = wait_for(lambda: 'DefaultStatementID' in (attrs(sns, name) or {}).get('Policy', '') and attrs(sns, name)['Policy'],
                   what='module default topic policy')
    assert json.loads(pol)['Statement'][0]['Condition'] == {'StringEquals': {'AWS:SourceAccount': ACCOUNT}}
    conn = secret_data('topic-t', namespace)  # what the app reads
    assert conn['TOPIC_PUBLISH'] == conn['TOPIC_ARN'] == arn(name) and conn['TOPIC_NAME'] == name
    kubectl('delete', XR, 't', '-n', namespace, '--wait', '--timeout=3m')
    wait_for(lambda: attrs(sns, name) is None, what='topic deleted')


def test_message_reaches_a_subscribed_registry_queue(namespace, sns, aws):
    """Topic -> SQS subscription; the Queue's own policy lets the topic send (one policy writer per queue)."""
    name, qname = f'{namespace}-orders', f'{namespace}-billing'
    q = yaml.safe_load(Path('xrds/queue/examples/minimal.yaml').read_text())
    q['metadata'] = {'name': 'billing', 'namespace': namespace}
    q['spec'].update({'name': qname, 'deletionPolicy': 'Delete', 'aws': {
        'region': 'us-east-1', 'createQueuePolicy': True, 'queuePolicyStatements': {'topic': {
            'actions': ['sqs:SendMessage'], 'principals': [{'type': 'Service', 'identifiers': ['sns.amazonaws.com']}],
            'condition': [{'test': 'ArnEquals', 'variable': 'aws:SourceArn', 'values': [arn(name)]}]}}}})
    apply(q)
    apply(topic(namespace, name, deletionPolicy='Delete', aws={'region': 'us-east-1', 'subscriptions': {'billing': {
        'protocol': 'sqs', 'endpoint': f'arn:aws:sqs:us-east-1:{ACCOUNT}:{qname}', 'rawMessageDelivery': True}}}))
    ready(namespace, 'queue.platform.zcentric.com', 'billing')
    xr = wait_for(lambda: (x := ready(namespace))['status']['aws'].get('subscriptions') and x, what='subscription in status')
    assert xr['status']['aws']['subscriptions']['billing']['arn'].startswith(arn(name) + ':')
    sqs = aws('sqs')
    url = sqs.get_queue_url(QueueName=qname)['QueueUrl']
    wait_for(lambda: 'Policy' in sqs.get_queue_attributes(QueueUrl=url, AttributeNames=['Policy']).get('Attributes', {}),
             what='queue policy')
    sns.publish(TopicArn=arn(name), Message='order 42 paid')
    msg = wait_for(lambda: sqs.receive_message(QueueUrl=url, WaitTimeSeconds=2).get('Messages'), what='message delivered')
    assert msg[0]['Body'] == 'order 42 paid'  # raw delivery: the message itself, no SNS envelope


def test_baseline_guardrail_reaches_aws(guarded, sns):
    name = f'{guarded}-g'
    apply(topic(guarded, name, deletionPolicy='Delete'))
    xr = ready(guarded)
    assert xr['status']['guardrails']['applied'] == [guarded]
    a = attrs(sns, name)
    assert a['KmsMasterKeyId'] == 'alias/aws/sns' and a['SignatureVersion'] == '2'


def test_violation_rejected(guarded, sns):
    name = f'{guarded}-bad'
    apply(topic(guarded, name, aws={'region': 'us-east-1', 'signatureVersion': 1}))
    xr = wait_for(lambda: condition(get(XR, 't', guarded), 'Synced').get('status') == 'False' and get(XR, 't', guarded),
                  what='Synced=False')
    assert 'signatureVersion' in condition(xr, 'Synced')['message'] and guarded in condition(xr, 'Synced')['message']
    assert attrs(sns, name) is None


def test_retain_keeps_topic(namespace, sns):
    name = f'{namespace}-keep'
    apply(topic(namespace, name))
    ready(namespace)
    kubectl('delete', XR, 't', '-n', namespace, '--wait', '--timeout=3m')
    assert attrs(sns, name) is not None
    sns.delete_topic(TopicArn=arn(name))  # the emulator keeps state until restart


def test_schema_rejects_bad_specs(namespace):
    def rejected(obj):
        r = subprocess.run(K + ['apply', '--dry-run=server', '-f', '-'], input=json.dumps(obj), text=True, capture_output=True)
        return r.returncode != 0 and r.stderr
    assert 'should match' in rejected(topic(namespace, 'Bad_Name'))
    no_block = topic(namespace, 'ok-name')
    del no_block['spec']['aws']
    assert 'spec.aws is required' in rejected(no_block)
    assert 'spec.gcp is required' in rejected(topic(namespace, 'ok-name', provider='gcp'))
