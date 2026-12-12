"""examples/upload-events: a team XRD composing the registry's Bucket and Queue (render; e2e in tests/e2e)."""
from pathlib import Path

import yaml

from harness import run

EX = Path('examples/upload-events')
SCRIPT = yaml.safe_load((EX / 'composition.yaml').read_text())['spec']['pipeline'][0]['input']['composite']
XR = yaml.safe_load((EX / 'xr.yaml').read_text())
ARN, URL = 'arn:aws:sqs:us-east-1:111122223333:my-team-invoices-events', 'https://sqs.us-east-1.amazonaws.com/111122223333/my-team-invoices-events'


def queue_observed(ready):
    return {'apiVersion': 'platform.zcentric.com/v1alpha1', 'kind': 'Queue', 'metadata': {'name': 'invoices'},
            'status': {'aws': {'queueArn': ARN, 'queueUrl': URL},
                       'conditions': [{'type': 'Ready', 'status': 'True' if ready else 'False', 'reason': 'Available'}]}}


def test_first_render_queue_with_bucket_policy_and_bucket_without_notification():
    out = run(XR, SCRIPT)
    q, b = out['resources']['queue'], out['resources']['bucket']
    assert (q['kind'], b['kind']) == ('Queue', 'Bucket') and q['metadata']['name'] == b['metadata']['name'] == 'invoices'
    assert q['spec']['name'] == 'my-team-invoices-events' and q['spec']['deadLetterQueue'] is True
    st = q['spec']['aws']['queuePolicyStatements']['bucket']
    assert st['condition'][0]['values'] == ['arn:aws:s3:::my-team-invoices']
    assert 'notification' not in b['spec']['aws'] and 'deletionPolicy' not in b['spec']
    assert out['xr']['status']['message'] == 'Waiting for the queue'


def test_notification_once_the_queue_is_ready():
    assert 'notification' not in run(XR, SCRIPT, observed={'queue': queue_observed(False)})['resources']['bucket']['spec']['aws']
    out = run(XR, SCRIPT, observed={'queue': queue_observed(True)})
    n = out['resources']['bucket']['spec']['aws']['notification']
    assert n == {'createSqsPolicy': False, 'sqsNotifications': {'uploads': {
        'queueArn': ARN, 'queueId': URL, 'events': ['s3:ObjectCreated:*', 's3:ObjectRemoved:*'], 'filterPrefix': 'incoming/'}}}
    assert out['xr']['status']['queueUrl'] == URL


def test_live_notification_kept_while_queue_not_ready():
    bucket = {'apiVersion': 'platform.zcentric.com/v1alpha1', 'kind': 'Bucket', 'metadata': {'name': 'invoices'},
              'spec': {'aws': {'notification': {'sqsNotifications': {}}}}}
    out = run(XR, SCRIPT, observed={'queue': queue_observed(False), 'bucket': bucket})
    assert 'notification' in out['resources']['bucket']['spec']['aws']


def test_default_events_and_deletion_policy_passed_through():
    x = {**XR, 'spec': {'name': 'my-team-invoices', 'region': 'us-east-1', 'deletionPolicy': 'Delete'}}
    out = run(x, SCRIPT, observed={'queue': queue_observed(True)})
    assert out['resources']['bucket']['spec']['aws']['notification']['sqsNotifications']['uploads']['events'] == ['s3:ObjectCreated:*']
    assert out['resources']['bucket']['spec']['deletionPolicy'] == out['resources']['queue']['spec']['deletionPolicy'] == 'Delete'
