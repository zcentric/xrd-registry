"""examples/upload-events on OrbStack k8s + aws-emulator: a team XRD composing the registry's Bucket and Queue."""
import json
from pathlib import Path

import pytest
import yaml

from conftest import apply, condition, get, kubectl, wait_for

pytestmark = pytest.mark.e2e
EX = Path('examples/upload-events')
XR = 'uploadbucket.apps.example.com'


@pytest.fixture(scope='module')
def installed():
    kubectl('apply', '-f', str(EX / 'definition.yaml'), '-f', str(EX / 'composition.yaml'))
    kubectl('wait', 'xrd', 'uploadbuckets.apps.example.com', '--for=condition=Established', '--timeout=2m')
    yield
    kubectl('delete', '-f', str(EX / 'composition.yaml'), '-f', str(EX / 'definition.yaml'), '--wait', '--timeout=3m', check=False)


def test_upload_event_reaches_the_queue(installed, namespace, s3, aws):
    x = yaml.safe_load((EX / 'xr.yaml').read_text())
    x['metadata']['namespace'] = namespace
    x['spec'].update({'name': f'{namespace}-inv'[:55], 'deletionPolicy': 'Force'})
    apply(x)
    try:
        xr = wait_for(lambda: condition(o := get(XR, 'invoices', namespace), 'Ready').get('status') == 'True' and o,
                      timeout=420, what='UploadBucket Ready')
        assert xr['status']['message'] == 'Sending events'
        bucket, url = xr['status']['bucket'], xr['status']['queueUrl']
        wait_for(lambda: s3.get_bucket_notification_configuration(Bucket=bucket).get('QueueConfigurations'),
                 what='notification configuration')
        s3.put_object(Bucket=bucket, Key='other/x.pdf', Body=b'x')  # outside filterPrefix
        s3.put_object(Bucket=bucket, Key='incoming/a.pdf', Body=b'x')
        sqs = aws('sqs')

        def events():
            msgs = sqs.receive_message(QueueUrl=url, WaitTimeSeconds=2, MaxNumberOfMessages=10).get('Messages', [])
            return [(r['eventName'], r['s3']['object']['key']) for m in msgs for r in json.loads(m['Body']).get('Records', [])]
        assert wait_for(events, timeout=60, what='ObjectCreated event') == [('ObjectCreated:Put', 'incoming/a.pdf')]
        # the registry XRs it composed, each with its own Secret for the app
        assert get('secret', 'queue-invoices', namespace) and get('secret', 'bucket-invoices', namespace)
    finally:
        kubectl('delete', XR, 'invoices', '-n', namespace, '--wait', '--timeout=4m', check=False)
