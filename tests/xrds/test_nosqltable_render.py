"""Render tests for NoSqlTable on AWS (DynamoDB) and GCP (Firestore; render only, no emulator). Guardrail engine: tests/core."""
import base64
import json
from pathlib import Path

import yaml

from harness import fatal, run

TABLE = 'registry.xrds.nosqltable.NoSqlTable'
EX = Path('xrds/nosqltable/examples')
NS = {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': 'default'}}
SETTINGS = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'xrd-registry-settings', 'namespace': 'crossplane-system'},
            'data': {'gcpProject': 'proj-1'}}
CLUSTER = [NS, SETTINGS]
KEY = 'arn:aws:kms:us-east-1:111122223333:key/abcd'
GKEY = 'projects/proj-1/locations/us/keyRings/r/cryptoKeys/t'
RETAIN = ['Observe', 'Create', 'Update', 'LateInitialize']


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


def arn(name='example-orders'):
    return f'arn:aws:dynamodb:us-east-1:111122223333:table/{name}'


def live(out, name):
    """Observed state after everything from `out` was created."""
    return {k: {**v, 'status': {'atProvider': {
        'arn': arn(name), 'id': f'projects/proj-1/databases/{name}' if k == 'database' else f'{name}/{k}',
        'project': 'proj-1', 'streamArn': f'{arn(name)}/stream/2026', 'streamLabel': '2026'}}}
        for k, v in out['resources'].items() if 'spec' in v}


def render(x, cluster=CLUSTER, rounds=3):
    """Render like successive reconciles: each round observes what the previous one desired."""
    out = run(x, TABLE, cluster=cluster)
    for _ in range(rounds - 1):
        if fatal(out):
            break
        out = run(x, TABLE, observed=live(out, x['spec']['name']), cluster=cluster)
    return out


def fp(out, key):
    return out['resources'][key]['spec']['forProvider']


def ok(out):
    assert not fatal(out), fatal(out)
    return out


def secret(out):
    return {k: base64.b64decode(v).decode() for k, v in out['resources']['connection-secret']['data'].items()}


# ---- AWS ---------------------------------------------------------------------------------

def test_aws_minimal_table():
    first = ok(run(example('minimal'), TABLE, cluster=CLUSTER))
    assert set(first['resources']) == {'table'}  # the Secret waits for the table's ARN
    out = ok(render(example('minimal')))
    assert set(out['resources']) == {'table', 'connection-secret'}
    t = out['resources']['table']
    assert (t['apiVersion'], t['kind']) == ('dynamodb.aws.m.upbound.io/v1beta1', 'Table')
    assert t['metadata']['annotations']['crossplane.io/external-name'] == 'example-orders'
    assert fp(out, 'table') == {
        'region': 'us-east-1', 'billingMode': 'PAY_PER_REQUEST', 'hashKey': 'id', 'streamEnabled': False,
        'deletionProtectionEnabled': True, 'ttl': {'enabled': False, 'attributeName': ''},
        'pointInTimeRecovery': {'enabled': False}, 'attribute': [{'name': 'id', 'type': 'S'}],
        'serverSideEncryption': {'enabled': False},
        'tags': {'Name': 'example-orders', 'managed-by': 'crossplane', 'xr-namespace': 'default', 'xr-name': 'orders'}}
    assert 'initProvider' not in t['spec']
    assert out['xr']['status']['aws']['tableArn'] == arn()
    assert secret(out) == {'NOSQLTABLE_NAME': 'example-orders', 'NOSQLTABLE_ARN': arn(), 'NOSQLTABLE_REGION': 'us-east-1',
                           'NOSQLTABLE_STREAM_ARN': f'{arn()}/stream/2026'}
    assert out['resources']['connection-secret']['metadata']['name'] == 'nosqltable-orders'


def test_aws_full_example():
    out = ok(render(example('full')))
    name = 'example-orders-full'
    t = out['resources']['table']['spec']
    assert t['initProvider'] == {'readCapacity': 5, 'writeCapacity': 5}  # autoscaler owns capacity after create
    f = t['forProvider']
    assert 'readCapacity' not in f and f['billingMode'] == 'PROVISIONED' and f['deletionProtectionEnabled'] is False
    assert f['globalSecondaryIndex'] == [{
        'name': 'by-status', 'projectionType': 'INCLUDE', 'nonKeyAttributes': ['total'], 'readCapacity': 5, 'writeCapacity': 5,
        'keySchema': [{'attributeName': 'status', 'keyType': 'HASH'}, {'attributeName': 'createdAt', 'keyType': 'RANGE'}]}]
    assert f['localSecondaryIndex'][0]['name'] == 'by-created'
    assert f['pointInTimeRecovery'] == {'enabled': True, 'recoveryPeriodInDays': 14}  # root pointInTimeRecovery
    assert f['ttl'] == {'enabled': True, 'attributeName': 'expiresAt'} and f['streamViewType'] == 'NEW_AND_OLD_IMAGES'
    assert 'globalTableWitness' not in f  # the module's autoscaled variant has no witness
    assert fp(out, 'table-read-target') == {
        'region': 'us-east-1', 'maxCapacity': 50, 'minCapacity': 5, 'resourceId': f'table/{name}',
        'scalableDimension': 'dynamodb:table:ReadCapacityUnits', 'serviceNamespace': 'dynamodb',
        'tags': {'team': 'orders', 'managed-by': 'crossplane', 'xr-namespace': 'default', 'xr-name': 'orders-full'}}
    pol = out['resources']['table-write-policy']
    assert pol['metadata']['annotations']['crossplane.io/external-name'] == f'DynamoDBWriteCapacityUtilization:table/{name}'
    assert pol['spec']['forProvider']['targetTrackingScalingPolicyConfiguration'] == {
        'predefinedMetricSpecification': {'predefinedMetricType': 'DynamoDBWriteCapacityUtilization'},
        'scaleInCooldown': 60, 'scaleOutCooldown': 60, 'targetValue': 60}
    idx = fp(out, 'index-by-status-read-target')
    assert idx['resourceId'] == f'table/{name}/index/by-status' and (idx['minCapacity'], idx['maxCapacity']) == (5, 20)
    assert 'index-by-status-write-policy' in out['resources']
    rp = fp(out, 'resource-policy')
    assert rp['resourceArn'] == arn(name) and json.loads(rp['policy'])['Statement'][0]['Resource'] == arn(name)
    assert out['resources']['connection-secret']['metadata']['name'] == 'orders-table'


def test_aws_ignore_gsi_changes_variant():
    gsi = [{'name': 'g', 'hashKey': 'id', 'projectionType': 'ALL', 'onDemandThroughput': {'maxReadRequestUnits': 5}}]
    out = ok(render(xr({'autoscalingEnabled': True, 'ignoreChangesGlobalSecondaryIndex': True, 'readCapacity': 1,
                        'globalSecondaryIndexes': gsi, 'warmThroughput': {'readUnitsPerSecond': 12000},
                        'importTable': {'inputFormat': 'CSV', 'bucket': 'b'}})))
    t = out['resources']['table']['spec']
    assert t['initProvider']['globalSecondaryIndex'] == [{
        'name': 'g', 'projectionType': 'ALL', 'keySchema': [{'attributeName': 'id', 'keyType': 'HASH'}]}]
    assert t['initProvider']['readCapacity'] == 1
    assert not {'globalSecondaryIndex', 'warmThroughput', 'importTable'} & set(t['forProvider'])
    # no autoscalingRead/Write: the module makes no table targets
    assert not [k for k in out['resources'] if k.endswith('-target')]


def test_aws_plain_table_passes_every_block():
    out = ok(render(xr({'globalTableWitness': {'regionName': 'us-west-2'}, 'replicaRegions': [
        {'regionName': 'us-east-2', 'consistencyMode': 'STRONG'}], 'importTable': {
        'inputFormat': 'CSV', 'bucket': 'b', 'keyPrefix': 'p/', 'inputFormatOptions': {'csv': {'delimiter': ';'}}}})))
    f = fp(out, 'table')
    assert f['globalTableWitness'] == {'regionName': 'us-west-2'}
    assert f['replica'] == [{'regionName': 'us-east-2', 'consistencyMode': 'STRONG'}]
    assert f['importTable'] == {'inputFormat': 'CSV', 'inputFormatOptions': {'csv': {'delimiter': ';'}},
                                's3BucketSource': {'bucket': 'b', 'keyPrefix': 'p/'}}


def test_aws_autoscaling_needs_minimum_capacity():
    assert 'readCapacity' in fatal(render(xr({'autoscalingEnabled': True, 'autoscalingRead': {'maxCapacity': 9}})))[0]


def test_aws_encryption_key_root_field():
    s = fp(ok(render(xr(encryptionKey={'aws': KEY}))), 'table')['serverSideEncryption']
    assert s == {'enabled': True, 'kmsKeyArn': KEY}
    assert 'us-west-2' in fatal(render(xr(encryptionKey={'aws': KEY.replace('us-east-1', 'us-west-2')})))[0]
    assert 'alias' in fatal(render(xr(encryptionKey={'aws': 'arn:aws:kms:us-east-1:111122223333:alias/x'})))[0]
    assert 'serverSideEncryptionEnabled' in fatal(render(xr({'serverSideEncryptionEnabled': False}, encryptionKey={'aws': KEY})))[0]


def test_deletion_policies():
    retain = render(xr())['resources']['table']['spec']
    assert retain['managementPolicies'] == RETAIN and retain['forProvider']['deletionProtectionEnabled'] is True
    for policy in ('Delete', 'Force'):
        t = render(xr(deletionPolicy=policy))['resources']['table']['spec']
        assert t['managementPolicies'] == ['*'] and t['forProvider']['deletionProtectionEnabled'] is False
    assert 'contradicts deletionPolicy Delete' in fatal(render(xr({'deletionProtectionEnabled': True}, deletionPolicy='Delete')))[0]
    assert fatal(render(xr({'deletionProtectionEnabled': False})))  # Retain wants protection on


def test_baseline_guardrail_defaults_and_locks():
    g = example('guardrail-baseline')
    out = ok(render(xr(), cluster=CLUSTER + [g]))
    f = fp(out, 'table')
    assert f['pointInTimeRecovery'] == {'enabled': True} and f['serverSideEncryption'] == {'enabled': True}
    assert f['billingMode'] == 'PAY_PER_REQUEST' and out['resources']['table']['spec']['managementPolicies'] == RETAIN
    assert 'serverSideEncryptionEnabled' in fatal(render(xr({'serverSideEncryptionEnabled': False}), cluster=CLUSTER + [g]))[0]
    # the root lock binds the cloud field it maps to
    assert 'pointInTimeRecovery' in fatal(render(xr({'pointInTimeRecoveryEnabled': False}), cluster=CLUSTER + [g]))[0]
    assert fatal(render(xr(deletionPolicy='Force'), cluster=CLUSTER + [g]))
    assert fp(ok(render(xr(encryptionKey={'aws': KEY}), cluster=CLUSTER + [g])), 'table')['serverSideEncryption']['kmsKeyArn'] == KEY


def test_org_tags_win_and_reserved_rejected():
    out = ok(render(xr(tags={'team': 'a', 'Name': 'mine'})))
    assert fp(out, 'table')['tags'] == {'team': 'a', 'Name': 'example-orders', 'managed-by': 'crossplane',
                                        'xr-namespace': 'default', 'xr-name': 'orders'}
    assert fatal(render(xr(tags={'managed-by': 'me'})))


def test_live_table_keeps_sub_resources_when_arn_briefly_missing():
    x = xr({'resourcePolicy': '{"Statement": []}'})
    out = ok(render(x))
    obs = live(out, 'example-orders')
    obs['table']['status']['atProvider'] = {}
    x['status'] = out['xr']['status']
    again = ok(run(x, TABLE, observed=obs, cluster=CLUSTER))
    assert fp(again, 'resource-policy')['resourceArn'] == arn()


# ---- GCP ---------------------------------------------------------------------------------

def test_gcp_minimal_database():
    first = ok(run(example('gcp-minimal'), TABLE, cluster=CLUSTER))
    assert set(first['resources']) == {'database'}
    out = ok(render(example('gcp-minimal')))
    assert set(out['resources']) == {'database', 'connection-secret'}
    d = out['resources']['database']
    assert (d['apiVersion'], d['kind']) == ('firestore.gcp.m.upbound.io/v1beta1', 'Database')
    assert d['metadata']['annotations']['crossplane.io/external-name'] == 'example-orders'
    assert fp(out, 'database') == {
        'project': 'proj-1', 'locationId': 'nam5', 'type': 'FIRESTORE_NATIVE', 'concurrencyMode': 'PESSIMISTIC',
        'deleteProtectionState': 'DELETE_PROTECTION_ENABLED', 'pointInTimeRecoveryEnablement': 'POINT_IN_TIME_RECOVERY_ENABLED',
        'databaseEdition': 'STANDARD', 'deletionPolicy': 'DELETE'}
    assert d['spec']['managementPolicies'] == RETAIN
    assert secret(out) == {'NOSQLTABLE_NAME': 'example-orders', 'NOSQLTABLE_ID': 'projects/proj-1/databases/example-orders',
                           'NOSQLTABLE_REGION': 'nam5', 'NOSQLTABLE_PROJECT': 'proj-1'}
    assert out['xr']['status']['gcp'] == {'databaseResourceId': 'example-orders',
                                          'databaseId': 'projects/proj-1/databases/example-orders'}


def test_gcp_full_example_indexes_and_fields():
    out = ok(render(example('gcp-full')))
    assert fp(out, 'database')['deleteProtectionState'] == 'DELETE_PROTECTION_DISABLED'
    assert fp(out, 'index-orders-by-status') == {
        'project': 'proj-1', 'database': 'example-orders-full', 'collection': 'orders', 'queryScope': 'COLLECTION',
        'apiScope': 'ANY_API', 'fields': [{'fieldPath': 'status', 'order': 'ASCENDING'},
                                          {'fieldPath': 'createdAt', 'order': 'DESCENDING'}]}
    ttl = out['resources']['field-orders-expiresat']
    assert ttl['metadata']['annotations']['crossplane.io/external-name'] == 'expiresAt'
    assert ttl['spec']['forProvider']['ttlConfig'] == {} and ttl['spec']['forProvider']['indexConfig'] == {'indexes': []}
    assert 'ttlConfig' not in fp(out, 'field-orders-payload')
    assert out['xr']['status']['gcp']['fieldIds'] == ['example-orders-full/field-orders-expiresat',
                                                      'example-orders-full/field-orders-payload']


def test_gcp_field_index_scopes_and_vector_index():
    out = ok(render(gxr({'fieldConfiguration': [{'collection': 'c', 'field': 'f', 'ascendingIndexQueryScope': ['COLLECTION'],
                                                  'arrayIndexQueryScope': ['COLLECTION_GROUP']}],
                         'compositeIndexConfiguration': [{'indexId': 'v', 'collection': 'c', 'fields': [
                             {'fieldPath': 'emb', 'vectorConfig': {'dimension': 3}}]}]})))
    assert fp(out, 'field-c-f')['indexConfig']['indexes'] == [
        {'order': 'ASCENDING', 'queryScope': 'COLLECTION'}, {'arrayConfig': 'CONTAINS', 'queryScope': 'COLLECTION_GROUP'}]
    assert fp(out, 'index-v')['fields'] == [{'fieldPath': 'emb', 'vectorConfig': {'dimension': 3, 'flat': {}}}]


def test_gcp_root_fields_and_deletion():
    out = ok(render(gxr(encryptionKey={'gcp': GKEY}, pointInTimeRecovery=False)))  # nam5 keys live in KMS location us
    assert fp(out, 'database')['cmekConfig'] == {'kmsKeyName': GKEY}
    assert fp(out, 'database')['pointInTimeRecoveryEnablement'] == 'POINT_IN_TIME_RECOVERY_DISABLED'
    assert 'europe' in fatal(render(gxr({'location': 'eur3'}, encryptionKey={'gcp': GKEY})))[0]
    assert 'contradicts' in fatal(render(gxr({'deleteProtectionState': 'DELETE_PROTECTION_DISABLED'})))[0]
    assert render(gxr(deletionPolicy='Force'))['resources']['database']['spec']['managementPolicies'] == ['*']
    g = example('guardrail-baseline')
    assert 'pointInTimeRecovery' in fatal(render(
        gxr({'pointInTimeRecoveryEnablement': 'POINT_IN_TIME_RECOVERY_DISABLED'}), cluster=CLUSTER + [g]))[0]


def test_gcp_database_id_rules():
    assert 'starts with a letter' in fatal(render(gxr(name='1orders')))[0]
    assert fatal(render(gxr(name='abc')))  # Firestore ids are 4-63 characters
