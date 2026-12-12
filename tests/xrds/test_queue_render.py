"""Render tests for Queue on AWS and GCP (GCP: render only, no emulator). Guardrail engine itself: tests/core."""
import json
from pathlib import Path

import yaml

from harness import fatal, run

QUEUE = 'registry.xrds.queue.Queue'
EX = Path('xrds/queue/examples')
API = 'platform.zcentric.com/v1alpha1'
NS = {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': 'default'}}
SETTINGS = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'xrd-registry-settings', 'namespace': 'crossplane-system'},
            'data': {'gcpProject': 'proj-1', 'gcpProjectNumber': '42'}}
CLUSTER = [NS, SETTINGS]
KEY = 'arn:aws:kms:us-east-1:111122223333:key/abcd'
GKEY = 'projects/proj-1/locations/global/keyRings/r/cryptoKeys/q'


def example(name):
    return yaml.safe_load((EX / f'{name}.yaml').read_text())


def xr(aws=None, ex='minimal', **spec):
    x = example(ex)
    x['spec'].update(spec)
    cloud = x['spec']['provider']
    x['spec'][cloud] = {**x['spec'].get(cloud, {}), **(aws or {})}
    return x


def gxr(gcp=None, **spec):
    return xr(gcp, ex='gcp-minimal', **spec)


def live(out):
    """Observed state after everything from `out` was created."""
    return {k: {**v, 'status': {'atProvider': {
        'id': f'projects/proj-1/x/{k}', 'project': 'proj-1', 'name': f'{k}-name',
        'arn': f'arn:aws:sqs:us-east-1:111122223333:{k}', 'url': f'https://sqs.us-east-1.amazonaws.com/111122223333/{k}'}}}
        for k, v in out['resources'].items() if 'spec' in v}


def render(x, cluster=CLUSTER, rounds=3):
    """Render like successive reconciles: each round observes what the previous one desired."""
    out = run(x, QUEUE, cluster=cluster)
    for _ in range(rounds - 1):
        if fatal(out):
            break
        out = run(x, QUEUE, observed=live(out), cluster=cluster)
    return out


def fp(out, key):
    return out['resources'][key]['spec']['forProvider']


def ok(out):
    assert not fatal(out), fatal(out)
    return out


def secret(out):
    import base64
    return {k: base64.b64decode(v).decode() for k, v in out['resources']['connection-secret']['data'].items()}


# ---- AWS ---------------------------------------------------------------------------------

def test_aws_minimal_one_queue_with_managed_sse():
    first = ok(run(example('minimal'), QUEUE, cluster=CLUSTER))
    assert set(first['resources']) == {'queue'}
    out = ok(render(example('minimal')))
    assert set(out['resources']) == {'queue', 'connection-secret'}
    q = fp(out, 'queue')
    assert q['name'] == 'example-jobs' and q['region'] == 'us-east-1' and q['fifoQueue'] is False
    assert q['sqsManagedSseEnabled'] is True and 'kmsMasterKeyId' not in q
    assert out['xr']['status']['aws']['queueArn'] == 'arn:aws:sqs:us-east-1:111122223333:queue'
    s = secret(out)
    assert s['QUEUE_SEND'] == s['QUEUE_RECEIVE'] == s['QUEUE_URL'] == 'https://sqs.us-east-1.amazonaws.com/111122223333/queue'
    assert s['QUEUE_NAME'] == 'example-jobs' and s['QUEUE_REGION'] == 'us-east-1'
    assert out['resources']['connection-secret']['metadata']['name'] == 'queue-jobs'


def test_aws_full_example():
    out = ok(render(example('full')))
    q, d = fp(out, 'queue'), fp(out, 'dlq')
    assert q['name'] == 'example-orders.fifo' and d['name'] == 'example-orders-dlq.fifo'
    assert q['visibilityTimeoutSeconds'] == 60 and d['visibilityTimeoutSeconds'] == 60  # dlq inherits
    assert q['messageRetentionSeconds'] == 345600 and d['messageRetentionSeconds'] == 1209600  # dlq override
    assert d['tags']['purpose'] == 'dead-letters' and d['tags']['team'] == 'orders' and d['tags']['managed-by'] == 'crossplane'
    assert json.loads(fp(out, 'redrive-policy')['redrivePolicy']) == {
        'deadLetterTargetArn': 'arn:aws:sqs:us-east-1:111122223333:dlq', 'maxReceiveCount': 3}
    assert json.loads(fp(out, 'dlq-redrive-allow-policy')['redriveAllowPolicy']) == {
        'redrivePermission': 'byQueue', 'sourceQueueArns': ['arn:aws:sqs:us-east-1:111122223333:queue']}
    pol = json.loads(fp(out, 'queue-policy')['policy'])
    assert pol['Statement'] == [{
        'Sid': 'AllowOrdersTopic', 'Effect': 'Allow', 'Principal': {'Service': 'sns.amazonaws.com'},
        'Action': 'sqs:SendMessage', 'Resource': 'arn:aws:sqs:us-east-1:111122223333:queue',
        'Condition': {'ArnEquals': {'aws:SourceArn': 'arn:aws:sns:us-east-1:111122223333:orders'}}}]
    assert fp(out, 'queue-policy')['queueUrl'].endswith('/queue')
    assert secret(out)['QUEUE_DLQ_RECEIVE'].endswith('/dlq')


def test_aws_policy_documents_merge_by_sid():
    src = json.dumps({'Statement': [{'Sid': 'A', 'Effect': 'Allow'}, {'Sid': 'B', 'Effect': 'Allow'}]})
    over = json.dumps({'Statement': [{'Sid': 'B', 'Effect': 'Deny'}]})
    out = ok(render(xr({'createQueuePolicy': True, 'sourceQueuePolicyDocuments': [src], 'overrideQueuePolicyDocuments': [over],
                        'queuePolicyStatements': {'A': {'actions': ['sqs:*'], 'principals': [{'type': '*', 'identifiers': ['*']}]}}})))
    st = json.loads(fp(out, 'queue-policy')['policy'])['Statement']
    assert [(s['Sid'], s['Effect']) for s in st] == [('A', 'Allow'), ('B', 'Deny')]
    assert st[0]['Principal'] == '*' and st[0]['Resource'].endswith(':queue')
    assert fatal(render(xr({'createQueuePolicy': True, 'sourceQueuePolicyDocuments': ['not json']})))


def test_aws_redrive_without_dlq_uses_given_policies():
    out = ok(render(xr({'redrivePolicy': {'deadLetterTargetArn': 'arn:aws:sqs:us-east-1:1:other', 'maxReceiveCount': 9},
                        'redriveAllowPolicy': {'redrivePermission': 'denyAll'}})))
    assert json.loads(fp(out, 'redrive-policy')['redrivePolicy'])['maxReceiveCount'] == 9
    assert json.loads(fp(out, 'redrive-allow-policy')['redriveAllowPolicy']) == {'redrivePermission': 'denyAll'}
    assert 'dlq' not in out['resources']


def test_max_receive_count_needs_dead_letter_queue():
    assert 'deadLetterQueue' in fatal(render(xr(maxReceiveCount=3)))[0]


def test_aws_encryption_key_replaces_managed_sse_on_both_queues():
    out = ok(render(xr(encryptionKey={'aws': KEY}, deadLetterQueue=True)))
    for key in ('queue', 'dlq'):
        assert fp(out, key)['kmsMasterKeyId'] == KEY and 'sqsManagedSseEnabled' not in fp(out, key)
    assert 'us-west-2' in fatal(render(xr(encryptionKey={'aws': KEY.replace('us-east-1', 'us-west-2')})))[0]


def test_baseline_guardrail_defaults_and_locks():
    g = example('guardrail-baseline')
    out = ok(render(xr(), cluster=CLUSTER + [g]))
    assert fp(out, 'dlq')['messageRetentionSeconds'] == 1209600 and fp(out, 'dlq')['sqsManagedSseEnabled'] is True
    assert json.loads(fp(out, 'redrive-policy')['redrivePolicy'])['maxReceiveCount'] == 5
    assert 'Delete' not in out['resources']['queue']['spec']['managementPolicies']
    assert fatal(render(xr({'sqsManagedSseEnabled': False}), cluster=CLUSTER + [g]))
    assert fatal(render(xr({'dlqRedriveAllowPolicy': {'redrivePermission': 'allowAll'}}), cluster=CLUSTER + [g]))
    assert fatal(render(xr(deletionPolicy='Force'), cluster=CLUSTER + [g]))
    # a key locked by the Guardrail wins over managed SSE (the lock on sqsManagedSseEnabled stays satisfied)
    g['spec']['locked']['encryptionKey'] = {'aws': KEY}
    assert fp(ok(render(xr(), cluster=CLUSTER + [g])), 'queue')['kmsMasterKeyId'] == KEY


def test_deletion_policies():
    assert render(xr())['resources']['queue']['spec']['managementPolicies'] == ['Observe', 'Create', 'Update', 'LateInitialize']
    for policy in ('Delete', 'Force'):
        assert render(xr(deletionPolicy=policy))['resources']['queue']['spec']['managementPolicies'] == ['*']


def test_org_tags_win_and_reserved_rejected():
    out = ok(render(xr(tags={'team': 'a'})))
    assert fp(out, 'queue')['tags'] == {'team': 'a', 'managed-by': 'crossplane', 'xr-namespace': 'default', 'xr-name': 'jobs'}
    assert fatal(render(xr(tags={'xr-name': 'other'})))
    assert fatal(render(xr({'dlqTags': {'managed-by': 'me'}}, deadLetterQueue=True)))


def test_live_queue_keeps_policies_when_arn_briefly_missing():
    x = xr({'createQueuePolicy': True, 'queuePolicyStatements': {'s': {'actions': ['sqs:SendMessage']}}}, deadLetterQueue=True)
    out = ok(render(x))
    obs = live(out)
    obs['queue']['status']['atProvider'] = {}
    x['status'] = out['xr']['status']
    again = ok(run(x, QUEUE, observed=obs, cluster=CLUSTER))
    assert {'queue-policy', 'redrive-policy', 'dlq-redrive-allow-policy'} <= set(again['resources'])


# ---- GCP ---------------------------------------------------------------------------------

def test_gcp_minimal_topic_and_default_subscription():
    out = ok(render(example('gcp-minimal')))
    assert set(out['resources']) == {'topic', 'subscription', 'connection-secret'}
    t, s = out['resources']['topic'], out['resources']['subscription']
    assert (t['apiVersion'], t['kind']) == ('pubsub.gcp.m.upbound.io/v1beta1', 'Topic')
    assert t['metadata']['annotations']['crossplane.io/external-name'] == 'example-jobs'
    assert s['metadata']['annotations']['crossplane.io/external-name'] == 'example-jobs'
    assert fp(out, 'topic')['project'] == 'proj-1' and fp(out, 'topic')['labels']['managed-by'] == 'crossplane'
    sub = fp(out, 'subscription')
    assert sub['topic'] == 'projects/proj-1/x/topic' and sub['ackDeadlineSeconds'] == 10
    assert sub['expirationPolicy'] == {'ttl': ''}  # never expires
    sec = secret(out)
    assert sec['QUEUE_SEND'] == sec['QUEUE_TOPIC'] == 'projects/proj-1/x/topic'
    assert sec['QUEUE_RECEIVE'] == 'projects/proj-1/x/subscription' and sec['QUEUE_PROJECT'] == 'proj-1'


def test_gcp_full_example_maps_root_fields():
    out = ok(render(example('gcp-full')))
    sub = fp(out, 'subscription')
    assert sub['enableMessageOrdering'] is True and sub['enableExactlyOnceDelivery'] is True
    assert sub['ackDeadlineSeconds'] == 60 and sub['messageRetentionDuration'] == '345600s'
    assert sub['deadLetterPolicy'] == {'deadLetterTopic': 'projects/proj-1/topics/example-orders-dlq', 'maxDeliveryAttempts': 5}
    assert sub['retryPolicy'] == {'minimumBackoff': '10s', 'maximumBackoff': '600s'}
    assert out['resources']['dlq-topic']['metadata']['annotations']['crossplane.io/external-name'] == 'example-orders-dlq'
    assert fp(out, 'dlq-subscription')['topic'] == 'projects/proj-1/x/dlq-topic'
    agent = 'serviceAccount:service-123456789012@gcp-sa-pubsub.iam.gserviceaccount.com'
    assert fp(out, 'subscription-dlq-publisher') == {'project': 'proj-1', 'role': 'roles/pubsub.publisher', 'member': agent,
                                                     'topic': 'projects/proj-1/topics/example-orders-dlq'}
    assert fp(out, 'subscription-dlq-subscriber')['subscription'] == 'projects/proj-1/x/subscription'
    assert fp(out, 'subscription-sa-subscriber')['member'] == 'serviceAccount:orders-worker@my-project.iam.gserviceaccount.com'
    push = fp(out, 'push-example-orders-audit')['pushConfig']
    assert push['pushEndpoint'] == 'https://audit.example.com/pubsub' and push['attributes'] == {'x-goog-version': 'v1'}
    assert fp(out, 'topic')['messageStoragePolicy'] == {'allowedPersistenceRegions': ['us-central1']}
    assert secret(out)['QUEUE_DLQ_RECEIVE'] == 'projects/proj-1/x/dlq-subscription'


def test_gcp_consumer_subscription_field_wins_over_root():
    sub = fp(ok(render(gxr({'subscription': {'ackDeadlineSeconds': 30}}, visibilityTimeoutSeconds=60))), 'subscription')
    assert sub['ackDeadlineSeconds'] == 30


def test_gcp_root_values_out_of_range_rejected():
    assert 'ack deadline' in fatal(render(gxr(visibilityTimeoutSeconds=900)))[0]
    assert 'GCP allows 600-604800' in fatal(render(gxr(messageRetentionSeconds=1209600)))[0]
    assert 'max delivery' in fatal(render(gxr(deadLetterQueue=True, maxReceiveCount=3)))[0]


def test_gcp_project_iam_needs_the_service_agent():
    out = ok(render(gxr({'grantTokenCreator': True})))
    assert fp(out, 'iam-serviceaccounttokencreator') == {
        'project': 'proj-1', 'role': 'roles/iam.serviceAccountTokenCreator',
        'member': 'serviceAccount:service-42@gcp-sa-pubsub.iam.gserviceaccount.com'}
    no_number = [NS, {**SETTINGS, 'data': {'gcpProject': 'proj-1'}}]
    assert 'gcpProjectNumber' in fatal(render(gxr({'grantTokenCreator': True}), cluster=no_number))[0]
    bq = ok(render(gxr({'bigquerySubscriptions': [{'name': 'to-bq', 'table': 'proj-1.ds.t'}]})))
    assert {'iam-metadataviewer', 'iam-dataeditor'} <= set(bq['resources'])
    assert fp(bq, 'bigquery-to-bq')['bigqueryConfig'] == {'table': 'proj-1.ds.t', 'useTopicSchema': False, 'useTableSchema': False,
                                                          'writeMetadata': False, 'dropUnknownFields': False}


def test_gcp_encryption_key_on_both_topics():
    out = ok(render(gxr(encryptionKey={'gcp': GKEY}, deadLetterQueue=True)))
    assert fp(out, 'topic')['kmsKeyName'] == GKEY and fp(out, 'dlq-topic')['kmsKeyName'] == GKEY


def test_gcp_baseline_locks_project_grants():
    g = example('guardrail-baseline')
    assert 'grantTokenCreator' in fatal(render(gxr({'grantTokenCreator': True}), cluster=CLUSTER + [g]))[0]
    out = ok(render(gxr(), cluster=CLUSTER + [g]))
    assert 'dlq-topic' in out['resources'] and not [k for k in out['resources'] if k.startswith('iam-')]


def test_gcp_name_must_start_with_letter():
    assert 'start with a letter' in fatal(render(gxr(name='1jobs')))[0]


def test_gcp_dead_letter_added_to_live_queue_keeps_subscription():
    """Turning on the DLQ later must not drop the live subscription while the new topic is created."""
    out = ok(render(gxr()))
    again = ok(run(gxr(deadLetterQueue=True), QUEUE, observed=live(out), cluster=CLUSTER))
    assert 'subscription' in again['resources']
    assert fp(again, 'subscription')['deadLetterPolicy']['deadLetterTopic'] == 'projects/proj-1/topics/example-jobs-dlq'
