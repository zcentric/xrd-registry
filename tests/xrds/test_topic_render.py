"""Render tests for Topic on AWS (SNS) and GCP (Pub/Sub; render only, no emulator). Guardrail engine itself: tests/core."""
import base64
import json
from pathlib import Path

import yaml

from harness import fatal, run

TOPIC = 'registry.xrds.topic.Topic'
EX = Path('xrds/topic/examples')
NS = {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': 'default'}}
SETTINGS = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'xrd-registry-settings', 'namespace': 'crossplane-system'},
            'data': {'gcpProject': 'proj-1', 'gcpProjectNumber': '42'}}
CLUSTER = [NS, SETTINGS]
KEY = 'arn:aws:kms:us-east-1:111122223333:key/abcd'
GKEY = 'projects/proj-1/locations/global/keyRings/r/cryptoKeys/t'
ARN = 'arn:aws:sns:us-east-1:111122223333:topic'


def example(name):
    return yaml.safe_load((EX / f'{name}.yaml').read_text())


def xr(cloud=None, ex='minimal', **spec):
    x = example(ex)
    x['spec'].update(spec)
    p = x['spec']['provider']
    x['spec'][p] = {**x['spec'].get(p, {}), **(cloud or {})}
    return x


def gxr(gcp=None, **spec):
    return xr(gcp, ex='gcp-minimal', **spec)


def live(out):
    """Observed state after everything from `out` was created."""
    return {k: {**v, 'status': {'atProvider': {
        'id': f'projects/proj-1/x/{k}', 'project': 'proj-1', 'owner': '111122223333',
        'arn': f'arn:aws:sns:us-east-1:111122223333:{k}'}}}
        for k, v in out['resources'].items() if 'spec' in v}


def render(x, cluster=CLUSTER, rounds=3):
    """Render like successive reconciles: each round observes what the previous one desired."""
    out = run(x, TOPIC, cluster=cluster)
    for _ in range(rounds - 1):
        if fatal(out):
            break
        out = run(x, TOPIC, observed=live(out), cluster=cluster)
    return out


def fp(out, key):
    return out['resources'][key]['spec']['forProvider']


def ok(out):
    assert not fatal(out), fatal(out)
    return out


def secret(out):
    return {k: base64.b64decode(v).decode() for k, v in out['resources']['connection-secret']['data'].items()}


# ---- AWS ---------------------------------------------------------------------------------

def test_aws_minimal_topic_then_default_policy():
    first = ok(run(example('minimal'), TOPIC, cluster=CLUSTER))
    assert set(first['resources']) == {'topic'}
    out = ok(render(example('minimal')))
    assert set(out['resources']) == {'topic', 'topic-policy', 'connection-secret'}
    t = out['resources']['topic']
    assert (t['apiVersion'], t['kind']) == ('sns.aws.m.upbound.io/v1beta1', 'Topic')
    assert t['metadata']['annotations']['crossplane.io/external-name'] == 'example-events'
    assert fp(out, 'topic') == {'region': 'us-east-1', 'fifoTopic': False, 'contentBasedDeduplication': False,
                                'tags': {'managed-by': 'crossplane', 'xr-namespace': 'default', 'xr-name': 'events'}}
    pol = fp(out, 'topic-policy')
    assert pol['arn'] == ARN
    st = json.loads(pol['policy'])['Statement']
    assert st == [{'Sid': 'DefaultStatementID', 'Effect': 'Allow', 'Principal': {'AWS': '*'},
                   'Action': ['sns:Subscribe', 'sns:SetTopicAttributes', 'sns:RemovePermission', 'sns:Publish',
                              'sns:ListSubscriptionsByTopic', 'sns:GetTopicAttributes', 'sns:DeleteTopic', 'sns:AddPermission'],
                   'Resource': ARN, 'Condition': {'StringEquals': {'AWS:SourceAccount': '111122223333'}}}]
    assert out['xr']['status']['aws']['topicArn'] == ARN and out['xr']['status']['aws']['topicName'] == 'example-events'
    s = secret(out)
    assert s == {'TOPIC_NAME': 'example-events', 'TOPIC_PUBLISH': ARN, 'TOPIC_ARN': ARN, 'TOPIC_REGION': 'us-east-1'}
    assert out['resources']['connection-secret']['metadata']['name'] == 'topic-events'


def test_aws_full_example():
    out = ok(render(example('full')))
    t = fp(out, 'topic')
    assert t['displayName'] == 'Orders' and t['kmsMasterKeyId'] == 'alias/aws/sns' and t['signatureVersion'] == 2
    assert t['sqsFailureFeedbackRoleArn'].endswith('role/sns-delivery-status') and t['sqsSuccessFeedbackSampleRate'] == 10
    assert 'httpFailureFeedbackRoleArn' not in t and 'policy' not in t
    st = json.loads(fp(out, 'topic-policy')['policy'])['Statement']
    assert [s['Sid'] for s in st] == ['DefaultStatementID', 'AllowOrdersServicePublish']
    assert st[1] == {'Sid': 'AllowOrdersServicePublish', 'Effect': 'Allow', 'Action': 'sns:Publish', 'Resource': ARN,
                     'Principal': {'AWS': 'arn:aws:iam::111122223333:role/orders-service'}}
    billing = fp(out, 'subscription-billing')
    assert billing == {'region': 'us-east-1', 'topicArn': ARN, 'protocol': 'sqs', 'rawMessageDelivery': True,
                       'endpoint': 'arn:aws:sqs:us-east-1:111122223333:example-billing',
                       'filterPolicy': '{"type": ["order.paid"]}'}
    assert fp(out, 'subscription-audit')['protocol'] == 'https'
    assert out['xr']['status']['aws']['subscriptions']['billing']['arn'].endswith(':subscription-billing')
    assert out['resources']['connection-secret']['metadata']['name'] == 'orders-topic'


def test_aws_fifo_topic_name_and_no_signature_version():
    t = fp(ok(render(xr({'fifoTopic': True, 'signatureVersion': 2, 'contentBasedDeduplication': True}))), 'topic')
    assert t['fifoTopic'] is True and 'signatureVersion' not in t and t['contentBasedDeduplication'] is True
    out = ok(render(xr({'fifoTopic': True})))
    assert out['resources']['topic']['metadata']['annotations']['crossplane.io/external-name'] == 'example-events.fifo'


def test_aws_given_policy_instead_of_policy_resource():
    doc = json.dumps({'Version': '2012-10-17', 'Statement': []})
    out = ok(render(xr({'createTopicPolicy': False, 'topicPolicy': doc})))
    assert 'topic-policy' not in out['resources'] and fp(out, 'topic')['policy'] == doc


def test_aws_policy_documents_merge_by_sid():
    src = json.dumps({'Statement': [{'Sid': 'A', 'Effect': 'Allow'}, {'Sid': 'DefaultStatementID', 'Effect': 'Allow'}]})
    over = json.dumps({'Statement': [{'Sid': 'A', 'Effect': 'Deny'}]})
    out = ok(render(xr({'sourceTopicPolicyDocuments': [src], 'overrideTopicPolicyDocuments': [over],
                        'enableDefaultTopicPolicy': True})))
    st = json.loads(fp(out, 'topic-policy')['policy'])['Statement']
    assert [(s['Sid'], s['Effect']) for s in st] == [('A', 'Deny'), ('DefaultStatementID', 'Allow')]
    assert 'Condition' in st[1]  # the module's default statement replaced the source one
    no_default = ok(render(xr({'enableDefaultTopicPolicy': False})))
    assert json.loads(fp(no_default, 'topic-policy')['policy'])['Statement'] == []
    assert fatal(render(xr({'sourceTopicPolicyDocuments': ['not json']})))


def test_aws_encryption_key_root_field():
    assert fp(ok(render(xr(encryptionKey={'aws': KEY}))), 'topic')['kmsMasterKeyId'] == KEY
    assert 'us-west-2' in fatal(render(xr(encryptionKey={'aws': KEY.replace('us-east-1', 'us-west-2')})))[0]


def test_baseline_guardrail_defaults_and_locks():
    g = example('guardrail-baseline')
    out = ok(render(xr(), cluster=CLUSTER + [g]))
    assert fp(out, 'topic')['kmsMasterKeyId'] == 'alias/aws/sns' and fp(out, 'topic')['signatureVersion'] == 2
    assert 'Delete' not in out['resources']['topic']['spec']['managementPolicies']
    assert 'signatureVersion' in fatal(render(xr({'signatureVersion': 1}), cluster=CLUSTER + [g]))[0]
    assert fatal(render(xr(deletionPolicy='Force'), cluster=CLUSTER + [g]))
    # a customer key wins over the Guardrail's default AWS-managed key
    assert fp(ok(render(xr(encryptionKey={'aws': KEY}), cluster=CLUSTER + [g])), 'topic')['kmsMasterKeyId'] == KEY


def test_deletion_policies():
    retain = render(xr())['resources']
    assert retain['topic']['spec']['managementPolicies'] == ['Observe', 'Create', 'Update', 'LateInitialize']
    assert retain['topic-policy']['spec']['managementPolicies'] == ['Observe', 'Create', 'Update', 'LateInitialize']
    for policy in ('Delete', 'Force'):
        assert render(xr(deletionPolicy=policy))['resources']['topic']['spec']['managementPolicies'] == ['*']


def test_org_tags_win_and_reserved_rejected():
    out = ok(render(xr(tags={'team': 'a'})))
    assert fp(out, 'topic')['tags'] == {'team': 'a', 'managed-by': 'crossplane', 'xr-namespace': 'default', 'xr-name': 'events'}
    assert fatal(render(xr(tags={'managed-by': 'me'})))


def test_live_topic_keeps_policy_and_subscriptions_when_arn_briefly_missing():
    x = xr({'subscriptions': {'q': {'protocol': 'sqs', 'endpoint': 'arn:aws:sqs:us-east-1:1:q'}}})
    out = ok(render(x))
    obs = live(out)
    obs['topic']['status']['atProvider'] = {}
    x['status'] = out['xr']['status']
    again = ok(run(x, TOPIC, observed=obs, cluster=CLUSTER))
    assert {'topic-policy', 'subscription-q'} <= set(again['resources'])
    assert fp(again, 'subscription-q')['topicArn'] == ARN


# ---- GCP ---------------------------------------------------------------------------------

def test_gcp_minimal_topic_only():
    out = ok(render(example('gcp-minimal')))
    assert set(out['resources']) == {'topic', 'connection-secret'}
    t = out['resources']['topic']
    assert (t['apiVersion'], t['kind']) == ('pubsub.gcp.m.upbound.io/v1beta1', 'Topic')
    assert t['metadata']['annotations']['crossplane.io/external-name'] == 'example-events'
    assert fp(out, 'topic')['project'] == 'proj-1' and fp(out, 'topic')['labels']['managed-by'] == 'crossplane'
    assert secret(out) == {'TOPIC_NAME': 'example-events', 'TOPIC_PUBLISH': 'projects/proj-1/x/topic',
                           'TOPIC_ID': 'projects/proj-1/x/topic', 'TOPIC_PROJECT': 'proj-1'}
    assert out['xr']['status']['gcp']['uri'] == 'pubsub.googleapis.com/projects/proj-1/x/topic'


def test_gcp_full_example_subscriptions():
    out = ok(render(example('gcp-full')))
    assert {'pull-example-orders-billing', 'push-example-orders-audit'} <= set(out['resources'])
    pull = fp(out, 'pull-example-orders-billing')
    assert pull['topic'] == 'projects/proj-1/x/topic' and pull['filter'] == 'attributes.type = "order.paid"'
    assert pull['ackDeadlineSeconds'] == 10 and 'expirationPolicy' not in pull  # module behaviour, unlike a Queue
    assert fp(out, 'pull-example-orders-billing-sa-subscriber')['member'] == \
        'serviceAccount:billing-worker@my-project.iam.gserviceaccount.com'
    assert fp(out, 'push-example-orders-audit')['pushConfig']['pushEndpoint'] == 'https://audit.example.com/pubsub'
    assert fp(out, 'topic')['messageRetentionDuration'] == '86400s'
    assert out['xr']['status']['gcp']['subscriptionNames'] == ['pull-example-orders-billing', 'push-example-orders-audit']


def test_gcp_encryption_key_and_baseline():
    assert fp(ok(render(gxr(encryptionKey={'gcp': GKEY}))), 'topic')['kmsKeyName'] == GKEY
    g = example('guardrail-baseline')
    assert 'grantTokenCreator' in fatal(render(gxr({'grantTokenCreator': True}), cluster=CLUSTER + [g]))[0]
    out = ok(render(gxr({'pushSubscriptions': [{'name': 'p', 'pushEndpoint': 'https://x'}]}), cluster=CLUSTER + [g]))
    assert not [k for k in out['resources'] if k.startswith('iam-')]


def test_gcp_name_must_start_with_letter():
    assert 'start with a letter' in fatal(render(gxr(name='1events')))[0]
