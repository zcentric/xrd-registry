"""Render tests for Bucket (aws). Guardrail engine behaviour itself is covered in tests/core."""
import json
from pathlib import Path

import yaml

from harness import fatal, run

BUCKET = 'registry.xrds.bucket.Bucket'
EX = Path('xrds/bucket/examples')
NS = {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': 'default'}}
SETTINGS = {'apiVersion': 'v1', 'kind': 'ConfigMap',
            'metadata': {'name': 'xrd-registry-settings', 'namespace': 'crossplane-system'},
            'data': {'awsAccountId': '000000000000', 'awsPartition': 'aws'}}
CLUSTER = [NS, SETTINGS]


def example(name):
    return yaml.safe_load((EX / f'{name}.yaml').read_text())


def xr(aws=None, **spec):
    x = example('minimal')
    x['spec'].update(spec)
    x['spec']['aws'].update(aws or {})
    return x


def observed_bucket(name='example-assets', abac=True):
    out = {'bucket': {'apiVersion': 's3.aws.m.upbound.io/v1beta1', 'kind': 'Bucket',
                      'metadata': {'name': 'assets-abc', 'namespace': 'default'},
                      'status': {'atProvider': {'id': name, 'arn': f'arn:aws:s3:::{name}',
                                                'bucketDomainName': f'{name}.s3.amazonaws.com'}}}}
    if abac:
        out['abac'] = {'apiVersion': 's3.aws.m.upbound.io/v1beta1', 'kind': 'BucketAbac',
                       'metadata': {'name': 'assets-def', 'namespace': 'default'},
                       'status': {'atProvider': {'id': name, 'bucket': name}}}
    return out


def render(x, cluster=CLUSTER, live=True):
    return run(x, BUCKET, observed=observed_bucket(x['spec']['name']) if live else None, cluster=cluster)


def fp(out, key):
    return out['resources'][key]['spec']['forProvider']


def policy(out):
    return json.loads(fp(out, 'policy')['policy'])


def test_minimal_first_render_only_bucket():
    out = render(example('minimal'), live=False)
    assert not fatal(out)
    assert set(out['resources']) == {'bucket'}  # sub-resources wait for the bucket id
    b = out['resources']['bucket']
    assert b['metadata']['annotations']['crossplane.io/external-name'] == 'example-assets'
    assert fp(out, 'bucket')['forceDestroy'] is False
    assert fp(out, 'bucket')['tags']['managed-by'] == 'crossplane'


def test_minimal_module_defaults_once_bucket_exists():
    out = render(example('minimal'))
    assert not fatal(out)
    assert set(out['resources']) == {'bucket', 'abac', 'public-access-block', 'connection-secret'}
    pab = fp(out, 'public-access-block')
    assert pab['bucket'] == 'example-assets'
    assert all(pab[k] for k in ('blockPublicAcls', 'blockPublicPolicy', 'ignorePublicAcls', 'restrictPublicBuckets'))
    assert out['xr']['status']['arn'] == 'arn:aws:s3:::example-assets'


def test_abac_enabled_before_other_settings():
    # S3 evaluates bucket-tag IAM conditions only once ABAC is on, so settings wait for it.
    out = run(example('minimal'), BUCKET, observed=observed_bucket(abac=False), cluster=CLUSTER)
    assert not fatal(out)
    assert set(out['resources']) == {'bucket', 'abac', 'connection-secret'}
    assert fp(out, 'abac') == {'region': 'us-east-1', 'bucket': 'example-assets', 'abacStatus': {'status': 'Enabled'}}


def test_existing_bucket_keeps_settings_while_abac_is_added():
    # Upgrade path: a live bucket gets the new BucketAbac; its existing settings must stay desired.
    observed = observed_bucket(abac=False)
    observed['public-access-block'] = {'apiVersion': 's3.aws.m.upbound.io/v1beta1', 'kind': 'BucketPublicAccessBlock',
                                       'metadata': {'name': 'assets-pab', 'namespace': 'default'},
                                       'spec': {'forProvider': {'bucket': 'example-assets'}}}
    out = run(example('minimal'), BUCKET, observed=observed, cluster=CLUSTER)
    assert {'bucket', 'abac', 'public-access-block'} <= set(out['resources'])
    assert fp(out, 'public-access-block')['bucket'] == 'example-assets'


def test_full_example():
    out = render(example('full'))
    assert not fatal(out), fatal(out)
    assert {'versioning', 'sse', 'policy', 'lifecycle', 'cors', 'ownership-controls',
            'intelligent-tiering-general', 'metric-0'} <= set(out['resources'])
    assert fp(out, 'versioning')['versioningConfiguration']['status'] == 'Enabled'
    rules = fp(out, 'lifecycle')['rule']
    assert rules[0]['filter'] == [{'prefix': 'tmp/'}]
    assert rules[0]['noncurrentVersionExpiration'] == [{'noncurrentDays': 7}]
    assert rules[1]['filter'] == [{'and': {'prefix': 'archive/', 'tags': {'tier': 'cold'}}}]
    assert fp(out, 'intelligent-tiering-general')['tiering'] == [{'accessTier': 'ARCHIVE_ACCESS', 'days': 180}]
    assert out['resources']['policy']['spec']['managementPolicies'] == ['*']  # deletionPolicy Delete


def test_user_policy_merged_with_module_statements():
    sids = [s.get('Sid') for s in policy(render(example('full')))['Statement']]
    assert sids == ['denyOutdatedTLS', 'denyInsecureTransport', 'AllowReadFromRole']
    user = policy(render(example('full')))['Statement'][2]
    assert user['Resource'] == 'arn:aws:s3:::example-logs/*'


def test_baseline_guardrail_locks_reach_mrs():
    out = render(xr(), cluster=CLUSTER + [example('guardrail-baseline')])
    assert not fatal(out), fatal(out)
    assert fp(out, 'ownership-controls')['rule'] == {'objectOwnership': 'BucketOwnerEnforced'}
    assert [s['Sid'] for s in policy(out)['Statement']] == ['denyOutdatedTLS', 'denyInsecureTransport']
    assert fp(out, 'versioning')['versioningConfiguration']['status'] == 'Enabled'
    assert fp(out, 'sse')['rule'][0]['applyServerSideEncryptionByDefault'] == {'sseAlgorithm': 'AES256'}
    assert 'Delete' not in out['resources']['bucket']['spec']['managementPolicies']


def test_baseline_rejects_public_acl_and_unlocking():
    g = example('guardrail-baseline')
    assert fatal(render(xr({'acl': 'public-read'}), cluster=CLUSTER + [g]))
    assert fatal(render(xr({'blockPublicAcls': False}), cluster=CLUSTER + [g]))
    assert fatal(render(xr(deletionPolicy='Force'), cluster=CLUSTER + [g]))


def test_baseline_exception_by_name():
    g = example('guardrail-baseline')
    g['spec']['exceptions'] = [{'name': 'site', 'match': {'name': '^company-.*-site$'},
                                'ignore': ['aws.blockPublicAcls', 'aws.acl'], 'reason': 'SEC-1'}]
    out = render(xr({'acl': 'public-read', 'blockPublicAcls': False}, name='company-www-site'),
                 cluster=CLUSTER + [g])
    assert not fatal(out), fatal(out)
    assert fp(out, 'public-access-block')['blockPublicAcls'] is False
    assert fp(out, 'acl')['acl'] == 'public-read'
    assert out['xr']['status']['guardrails']['exceptions']


def test_deletion_policies():
    retain = render(xr())
    assert retain['resources']['bucket']['spec']['managementPolicies'] == ['Observe', 'Create', 'Update', 'LateInitialize']
    assert fp(render(xr(deletionPolicy='Delete')), 'bucket')['forceDestroy'] is False
    force = render(xr(deletionPolicy='Force'))
    assert fp(force, 'bucket')['forceDestroy'] is True
    assert force['resources']['bucket']['spec']['managementPolicies'] == ['*']


def test_org_tags_win_and_reserved_rejected():
    out = render(xr(tags={'team': 'a'}))
    assert fp(out, 'bucket')['tags']['xr-name'] == 'assets'
    assert fatal(render(xr(tags={'xr-name': 'other'})))


def test_directory_bucket():
    out = render(xr({'isDirectoryBucket': True, 'availabilityZoneId': 'use1-az4', 'attachPolicy': True,
                     'policy': '{"Statement":[{"Sid":"x","Effect":"Allow","Principal":"*","Action":"s3express:*","Resource":"_S3_BUCKET_ARN_"}]}',
                     'attachDenyInsecureTransportPolicy': True}))
    assert not fatal(out), fatal(out)
    b = out['resources']['bucket']
    assert b['kind'] == 'DirectoryBucket'
    assert b['metadata']['annotations']['crossplane.io/external-name'] == 'example-assets--use1-az4--x-s3'
    assert 'public-access-block' not in out['resources']
    assert 'abac' not in out['resources']  # directory buckets always evaluate tags
    st = policy(out)['Statement']
    assert [s['Sid'] for s in st] == ['x']  # deny-* statements do not apply to directory buckets
    assert st[0]['Resource'] == 'arn:aws:s3express:us-east-1:000000000000:bucket/example-assets--use1-az4--x-s3'


def test_account_needed_but_missing_is_rejected():
    out = render(xr({'attachWafLogDeliveryPolicy': True}), cluster=[NS])
    assert fatal(out) and 'aws.accountId' in fatal(out)[0]


def test_grants_and_replication_shapes():
    out = render(xr({
        'grant': [{'type': 'CanonicalUser', 'permission': 'FULL_CONTROL', 'id': 'abc'}],
        'owner': {'id': 'abc'},
        'replicationConfiguration': {'role': 'arn:aws:iam::000000000000:role/r', 'rules': [{
            'id': 'all', 'status': 'true', 'deleteMarkerReplication': 'false',
            'filter': {'prefix': 'a/', 'tags': {'x': 'y'}},
            'destination': {'bucket': 'arn:aws:s3:::dst', 'replicationTime': {'status': 'Enabled', 'minutes': 15},
                            'metrics': {'minutes': 15}}}]}}))
    assert not fatal(out), fatal(out)
    assert fp(out, 'acl')['accessControlPolicy']['grant'][0]['grantee'] == {'type': 'CanonicalUser', 'id': 'abc'}
    r = fp(out, 'replication')['rule'][0]
    assert r['status'] == 'Enabled' and r['deleteMarkerReplication'] == {'status': 'Disabled'}
    assert r['filter'] == {'and': {'prefix': 'a/', 'tags': {'x': 'y'}}}
    assert r['destination']['replicationTime'] == {'status': 'Enabled', 'time': {'minutes': 15}}
    assert r['destination']['metrics'] == {'status': 'Disabled', 'eventThreshold': {'minutes': 15}}


def test_connection_secret_once_the_bucket_exists():
    import base64
    assert 'connection-secret' not in render(example('minimal'), live=False)['resources']
    x = example('minimal')
    obs = observed_bucket(x['spec']['name'])
    obs['bucket']['status']['atProvider']['bucketRegionalDomainName'] = 'example-assets.s3.us-east-1.amazonaws.com'
    sec = run(x, BUCKET, observed=obs, cluster=CLUSTER)['resources']['connection-secret']
    assert sec['kind'] == 'Secret' and sec['metadata']['name'] == f"bucket-{x['metadata']['name']}"
    assert {k: base64.b64decode(v).decode() for k, v in sec['data'].items()} == {
        'BUCKET_NAME': 'example-assets', 'BUCKET_REGION': 'us-east-1', 'BUCKET_ARN': 'arn:aws:s3:::example-assets',
        'BUCKET_URL': 's3://example-assets', 'BUCKET_ENDPOINT': 'example-assets.s3.us-east-1.amazonaws.com'}


KEY = 'arn:aws:kms:us-east-1:111122223333:key/1234abcd-12ab-34cd-56ef-1234567890ab'


def test_encryption_key_makes_sse_kms():
    rule = fp(render(xr(encryptionKey={'aws': KEY})), 'sse')['rule'][0]
    assert rule['applyServerSideEncryptionByDefault'] == {'sseAlgorithm': 'aws:kms', 'kmsMasterKeyId': KEY}


def test_encryption_key_locked_by_guardrail_replaces_default_aes256():
    g = example('guardrail-baseline')
    g['spec']['locked']['encryptionKey'] = {'aws': KEY}
    out = render(xr(), cluster=CLUSTER + [g])
    assert not fatal(out), fatal(out)
    rule = fp(out, 'sse')['rule'][0]
    assert rule['applyServerSideEncryptionByDefault'] == {'sseAlgorithm': 'aws:kms', 'kmsMasterKeyId': KEY}
    assert rule['bucketKeyEnabled'] is True  # baseline default: fewer KMS calls

    sse = {'serverSideEncryptionConfiguration': {'rule': {'applyServerSideEncryptionByDefault': {'sseAlgorithm': 'AES256'}}}}
    msg = fatal(render(xr(sse), cluster=CLUSTER + [g]))
    assert 'spec.encryptionKey.aws is locked by Guardrail bucket-baseline' in msg[0], msg
    msg = fatal(render(xr(encryptionKey={'aws': KEY.replace('1234abcd', 'ffffffff')}), cluster=CLUSTER + [g]))
    assert 'spec.encryptionKey.aws is locked' in msg[0], msg


def test_encryption_key_in_another_region_rejected():
    msg = fatal(render(xr({'region': 'us-west-2'}, encryptionKey={'aws': KEY})))
    assert 'InvalidSpec' not in msg[0] and 'the key is in us-east-1, this resource in us-west-2' in msg[0], msg


QUEUE_ARN = 'arn:aws:sqs:us-east-1:000000000000:uploads'
TOPIC_ARN = 'arn:aws:sns:us-east-1:000000000000:uploads'
FN_ARN = 'arn:aws:lambda:us-east-1:000000000000:function:thumbs'
NOTIFY = {'notification': {
    'sqsNotifications': {'uploads': {'queueArn': QUEUE_ARN, 'events': ['s3:ObjectCreated:*'], 'filterSuffix': '.json'}},
    'snsNotifications': {'topic': {'id': 'to-topic', 'topicArn': TOPIC_ARN, 'events': ['s3:ObjectRemoved:*']}},
    'lambdaNotifications': {'thumbs': {'functionArn': FN_ARN, 'events': ['s3:ObjectCreated:Put'], 'filterPrefix': 'img/'}}}}


def with_targets(out, x):
    """Observed state once the targets' policies exist (the bucket is live)."""
    obs = observed_bucket(x['spec']['name'])
    for k, v in out['resources'].items():
        if k.startswith('notification-'):
            obs[k] = {**v, 'status': {'atProvider': {'id': f'{k}-id'}}}
    return obs


def test_notifications_wait_for_target_policies_then_configure():
    x = xr(NOTIFY)
    first = render(x)
    assert not fatal(first), fatal(first)
    assert 'notification' not in first['resources']  # S3 validates delivery permission: policies go first
    q = fp(first, 'notification-sqs-uploads')
    assert q['queueUrl'] == 'https://sqs.us-east-1.amazonaws.com/000000000000/uploads'
    assert json.loads(q['policy'])['Statement'] == [{
        'Sid': 'AllowSQSS3BucketNotification', 'Effect': 'Allow', 'Principal': {'Service': 's3.amazonaws.com'},
        'Action': 'sqs:SendMessage', 'Resource': QUEUE_ARN,
        'Condition': {'ArnEquals': {'aws:SourceArn': 'arn:aws:s3:::example-assets'}}}]
    assert fp(first, 'notification-sns-topic')['arn'] == TOPIC_ARN
    lam = fp(first, 'notification-lambda-thumbs')
    assert lam['functionName'] == FN_ARN and lam['principal'] == 's3.amazonaws.com'
    assert lam['sourceArn'] == 'arn:aws:s3:::example-assets'
    out = run(x, BUCKET, observed=with_targets(first, x), cluster=CLUSTER)
    n = fp(out, 'notification')
    assert n['queue'] == [{'id': 'uploads', 'queueArn': QUEUE_ARN, 'events': ['s3:ObjectCreated:*'], 'filterSuffix': '.json'}]
    assert n['topic'] == [{'id': 'to-topic', 'topicArn': TOPIC_ARN, 'events': ['s3:ObjectRemoved:*']}]
    assert n['lambdaFunction'] == [{'id': 'thumbs', 'lambdaFunctionArn': FN_ARN, 'events': ['s3:ObjectCreated:Put'],
                                    'filterPrefix': 'img/'}]
    assert n['bucket'] == 'example-assets' and 'expectedBucketOwner' not in n


def test_notifications_without_target_policies():
    x = xr({'notification': {'createSqsPolicy': False, 'eventbridge': True,
                             'sqsNotifications': {'q': {'queueArn': QUEUE_ARN, 'events': ['s3:ObjectCreated:*']}}}})
    out = render(x)
    assert not [k for k in out['resources'] if k.startswith('notification-')]
    assert fp(out, 'notification')['eventbridge'] is True and fp(out, 'notification')['queue'][0]['queueArn'] == QUEUE_ARN


def test_live_notification_kept_while_a_new_target_policy_is_created():
    x = xr({'notification': {'eventbridge': True}})
    obs = {**observed_bucket('example-assets'), 'notification': {'apiVersion': 's3.aws.m.upbound.io/v1beta1',
           'kind': 'BucketNotification', 'metadata': {'name': 'n'}, 'status': {'atProvider': {'id': 'example-assets'}}}}
    x['spec']['aws']['notification']['sqsNotifications'] = {'q': {'queueArn': QUEUE_ARN, 'events': ['s3:ObjectCreated:*']}}
    out = run(x, BUCKET, observed=obs, cluster=CLUSTER)
    assert 'notification' in out['resources'] and 'notification-sqs-q' in out['resources']


def test_notification_rejects_bad_queue_arn_and_directory_buckets():
    assert 'not an SQS queue ARN' in fatal(render(xr({'notification': {'sqsNotifications': {
        'q': {'queueArn': 'arn:aws:sns:us-east-1:1:x', 'events': ['s3:ObjectCreated:*']}}}})))[0]
    assert 'directory buckets' in fatal(render(xr({'isDirectoryBucket': True, 'availabilityZoneId': 'use1-az4',
                                                   'notification': {'eventbridge': True}})))[0]
