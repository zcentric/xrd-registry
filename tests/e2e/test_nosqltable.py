"""NoSqlTable (aws) on OrbStack k8s + aws-emulator. Run: make up install && make e2e XRD=nosqltable"""
import json
import subprocess
from pathlib import Path

import pytest
import yaml
from botocore.exceptions import ClientError

from conftest import K, apply, condition, get, kubectl, secret_data, wait_for

pytestmark = pytest.mark.e2e
EX = Path('xrds/nosqltable/examples')
XR = 'nosqltable.platform.zcentric.com'


def table(ns, name, aws=None, **spec):
    x = yaml.safe_load((EX / 'minimal.yaml').read_text())
    x['metadata'] = {'name': 't', 'namespace': ns}
    x['spec'].update({'name': name, **spec})
    x['spec']['aws'].update(aws or {})
    return x


def ready(ns, name='t'):
    return wait_for(lambda: condition(get(XR, name, ns), 'Ready').get('status') == 'True' and get(XR, name, ns),
                    what=f'{ns}/{name} Ready')


@pytest.fixture(scope='module')
def ddb(aws):
    return aws('dynamodb')


def describe(ddb, name):
    try:
        return ddb.describe_table(TableName=name)['Table']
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


def test_minimal_ready_then_deleted(namespace, ddb):
    name = f'{namespace}-min'
    apply(table(namespace, name, deletionPolicy='Delete'))
    xr = ready(namespace)
    t = describe(ddb, name)
    assert xr['status']['aws']['tableArn'] == t['TableArn']
    assert t['KeySchema'] == [{'AttributeName': 'id', 'KeyType': 'HASH'}] and not t.get('DeletionProtectionEnabled')
    # provider IAM scopes DynamoDB by this tag (xrds/nosqltable/iam/provider-policy.json)
    tags = {x['Key']: x['Value'] for x in ddb.list_tags_of_resource(ResourceArn=t['TableArn'])['Tags']}
    assert tags['managed-by'] == 'crossplane' and tags['Name'] == name
    conn = secret_data('nosqltable-t', namespace)  # what the app reads
    assert conn['NOSQLTABLE_NAME'] == name and conn['NOSQLTABLE_ARN'] == t['TableArn'] and conn['NOSQLTABLE_REGION'] == 'us-east-1'
    kubectl('delete', XR, 't', '-n', namespace, '--wait', '--timeout=3m')
    wait_for(lambda: describe(ddb, name) is None, what='table deleted')


def test_stream_and_ttl(namespace, ddb):
    name = f'{namespace}-stream'
    apply(table(namespace, name, deletionPolicy='Delete', aws={
        'streamEnabled': True, 'streamViewType': 'NEW_IMAGE', 'ttlEnabled': True, 'ttlAttributeName': 'expiresAt'}))
    xr = wait_for(lambda: (x := ready(namespace))['status']['aws'].get('tableStreamArn') and x, what='stream ARN in status')
    assert describe(ddb, name)['StreamSpecification'] == {'StreamEnabled': True, 'StreamViewType': 'NEW_IMAGE'}
    assert secret_data('nosqltable-t', namespace)['NOSQLTABLE_STREAM_ARN'] == xr['status']['aws']['tableStreamArn']
    ttl = ddb.describe_time_to_live(TableName=name)['TimeToLiveDescription']
    assert ttl['AttributeName'] == 'expiresAt'


def test_baseline_guardrail_reaches_aws(guarded, ddb):
    name = f'{guarded}-g'
    apply(table(guarded, name))
    xr = ready(guarded)
    assert xr['status']['guardrails']['applied'] == [guarded]
    t = describe(ddb, name)
    assert t['DeletionProtectionEnabled'] is True and t['SSEDescription']['Status'] == 'ENABLED'
    pitr = ddb.describe_continuous_backups(TableName=name)['ContinuousBackupsDescription']
    assert pitr['PointInTimeRecoveryDescription']['PointInTimeRecoveryStatus'] == 'ENABLED'
    _drop(ddb, guarded, name)


def test_violation_rejected(guarded, ddb):
    name = f'{guarded}-bad'
    apply(table(guarded, name, aws={'serverSideEncryptionEnabled': False}))
    xr = wait_for(lambda: condition(get(XR, 't', guarded), 'Synced').get('status') == 'False' and get(XR, 't', guarded),
                  what='Synced=False')
    msg = condition(xr, 'Synced')['message']
    assert 'serverSideEncryptionEnabled' in msg and guarded in msg
    assert describe(ddb, name) is None


def test_retain_keeps_table(namespace, ddb):
    name = f'{namespace}-keep'
    apply(table(namespace, name))
    ready(namespace)
    assert describe(ddb, name)['DeletionProtectionEnabled'] is True
    _drop(ddb, namespace, name)


def _drop(ddb, ns, name):
    """Delete a Retain XR: the table stays (orphaned, protected); clean it up by hand."""
    kubectl('delete', XR, 't', '-n', ns, '--wait', '--timeout=3m')
    assert describe(ddb, name) is not None
    ddb.update_table(TableName=name, DeletionProtectionEnabled=False)
    ddb.delete_table(TableName=name)


def test_schema_rejects_bad_specs(namespace):
    def rejected(obj):
        r = subprocess.run(K + ['apply', '--dry-run=server', '-f', '-'], input=json.dumps(obj), text=True, capture_output=True)
        return r.returncode != 0 and r.stderr
    assert 'should match' in rejected(table(namespace, 'Bad_Name'))
    no_block = table(namespace, 'ok-name')
    del no_block['spec']['aws']
    assert 'spec.aws is required' in rejected(no_block)
    assert 'spec.gcp is required' in rejected(table(namespace, 'ok-name', provider='gcp'))
    assert 'streamViewType is required' in rejected(table(namespace, 'ok-name', aws={'streamEnabled': True}))
