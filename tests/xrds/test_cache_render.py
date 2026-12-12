"""Render tests for Cache (aws). Guardrail engine behaviour itself is covered in tests/core."""
from pathlib import Path

import yaml

from harness import fatal, run

CACHE = 'registry.xrds.cache.Cache'
EX = Path('xrds/cache/examples')
API = 'platform.zcentric.com/v1alpha1'
NS = {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': 'default'}}


def network(name='main', ready=True, **aws):
    return {'apiVersion': API, 'kind': 'NetworkLookup', 'metadata': {'name': name, 'namespace': 'default'},
            'status': {'conditions': [{'type': 'Ready', 'status': 'True' if ready else 'False'}],
                       'message': 'Found vpc-1' if ready else '0 VPCs match tags',
                       'aws': {'vpcId': 'vpc-1', 'elasticacheSubnets': ['sub-c1', 'sub-c2'],
                               'privateSubnets': ['sub-p1', 'sub-p2'], **aws}}}


CLUSTER = [NS, network()]


def example(name):
    return yaml.safe_load((EX / f'{name}.yaml').read_text())


def xr(aws=None, **spec):
    x = example('minimal')
    x['spec'].update(spec)
    x['spec']['aws'].update(aws or {})
    return x


def live(out):
    """Observed state after everything from `out` was created: each MR has an id and arn."""
    return {k: {**v, 'status': {'atProvider': {'id': f'{k}-id', 'arn': f'arn:{k}', 'primaryEndpointAddress': f'{k}.cache'}}}
            for k, v in out['resources'].items()}


def render(x, cluster=CLUSTER, rounds=3):
    """Render like successive reconciles: each round observes what the previous one desired."""
    out = run(x, CACHE, cluster=cluster)
    for _ in range(rounds - 1):
        if fatal(out):
            break
        out = run(x, CACHE, observed=live(out), cluster=cluster)
    return out


def fp(out, key):
    return out['resources'][key]['spec']['forProvider']


def test_first_render_waits_for_dependencies():
    out = run(example('minimal'), CACHE, cluster=CLUSTER)
    assert not fatal(out)
    assert set(out['resources']) == {'security-group', 'subnet-group', 'log-group-slow-log'}
    assert fp(out, 'security-group')['vpcId'] == 'vpc-1' and fp(out, 'security-group')['name'] == 'example-sessions'
    assert fp(out, 'subnet-group')['subnetIds'] == ['sub-c1', 'sub-c2']
    assert out['resources']['log-group-slow-log']['metadata']['annotations']['crossplane.io/external-name'] == \
        '/aws/elasticache/example-sessions'


def test_minimal_replication_group():
    out = render(example('minimal'))
    assert not fatal(out), fatal(out)
    rg = fp(out, 'replication-group')
    assert out['resources']['replication-group']['metadata']['annotations']['crossplane.io/external-name'] == 'example-sessions'
    assert rg['engine'] == 'redis' and rg['port'] == 6379 and rg['description'] == 'Replication group'
    assert rg['atRestEncryptionEnabled'] == 'true' and rg['transitEncryptionEnabled'] is True
    assert rg['securityGroupIds'] == ['security-group-id'] and rg['subnetGroupName'] == 'subnet-group-id'
    assert rg['logDeliveryConfiguration'] == [{'destination': 'log-group-slow-log-id', 'destinationType': 'cloudwatch-logs',
                                               'logFormat': 'json', 'logType': 'slow-log'}]
    assert 'finalSnapshotIdentifier' not in rg  # Retain never deletes
    assert out['xr']['status']['aws']['replicationGroupPrimaryEndpointAddress'] == 'replication-group.cache'
    assert out['xr']['status']['aws']['securityGroupId'] == 'security-group-id'


def test_network_tier_choice_and_explicit_override():
    no_cache_tier = [NS, network(elasticacheSubnets=[])]
    assert fp(run(xr(), CACHE, cluster=no_cache_tier), 'subnet-group')['subnetIds'] == ['sub-p1', 'sub-p2']
    out = run(xr(networkRef={'name': 'main', 'subnets': 'private'}), CACHE, cluster=CLUSTER)
    assert fp(out, 'subnet-group')['subnetIds'] == ['sub-p1', 'sub-p2']
    out = run(xr({'subnetIds': ['sub-x'], 'vpcId': 'vpc-x'}), CACHE, cluster=CLUSTER)
    assert fp(out, 'subnet-group')['subnetIds'] == ['sub-x'] and fp(out, 'security-group')['vpcId'] == 'vpc-x'
    out = run(xr(networkRef={'name': 'main', 'subnets': 'intra'}), CACHE, cluster=CLUSTER)
    assert 'no intra subnets' in fatal(out)[0]


def test_dependency_missing_on_create_composes_nothing():
    out = run(example('minimal'), CACHE, cluster=[NS])
    assert out['resources'] == {}
    assert out['xr']['status']['message'] == 'Waiting for NetworkLookup main: not found'
    out = run(example('minimal'), CACHE, cluster=[NS, network(ready=False)])
    assert out['resources'] == {} and '0 VPCs match' in out['xr']['status']['message']


def test_dependency_lost_keeps_live_resources():
    observed = live(render(example('minimal')))
    xr_live = {**example('minimal'), 'status': {'message': 'Composed', 'aws': {'replicationGroupPrimaryEndpointAddress': 'primary.example'}}}
    out = run(xr_live, CACHE, observed=observed, cluster=[NS])
    assert set(out['resources']) == set(observed)
    assert out['resources']['subnet-group']['spec']['forProvider']['subnetIds'] == ['sub-c1', 'sub-c2']
    assert 'Waiting for NetworkLookup main' in out['xr']['status']['message']
    assert out['xr']['status']['aws']['replicationGroupPrimaryEndpointAddress'] == 'primary.example'  # apps keep their endpoint


def test_full_example():
    out = render(example('full'))
    assert not fatal(out), fatal(out)
    assert {'parameter-group-valkey8', 'sg-rule-app', 'log-group-engine-log'} <= set(out['resources'])
    rg = fp(out, 'replication-group')
    assert rg['engine'] == 'valkey' and rg['automaticFailoverEnabled'] is True and rg['numCacheClusters'] == 2
    assert rg['authTokenSecretRef'] == {'name': 'orders-cache-auth', 'key': 'token'}
    assert rg['parameterGroupName'] == 'parameter-group-valkey8-id'
    assert rg['finalSnapshotIdentifier'] == 'example-orders-final'
    assert fp(out, 'parameter-group-valkey8')['parameter'] == [{'name': 'maxmemory-policy', 'value': 'allkeys-lru'}]
    rule = fp(out, 'sg-rule-app')
    assert out['resources']['sg-rule-app']['kind'] == 'SecurityGroupIngressRule'
    assert (rule['fromPort'], rule['toPort'], rule['ipProtocol']) == (6379, 6379, 'tcp')
    assert rule['securityGroupId'] == 'security-group-id'
    assert fp(out, 'log-group-slow-log')['retentionInDays'] == 30
    assert fp(out, 'replication-group')['tags']['team'] == 'orders'


def test_cluster_mode_adds_parameter_and_failover():
    out = render(xr({'clusterModeEnabled': True, 'numNodeGroups': 2, 'replicasPerNodeGroup': 1, 'numCacheClusters': 3,
                     'createParameterGroup': True, 'parameterGroupFamily': 'redis7'}))
    rg = fp(out, 'replication-group')
    assert rg['numNodeGroups'] == 2 and 'numCacheClusters' not in rg and rg['automaticFailoverEnabled'] is True
    assert fp(out, 'parameter-group-redis7')['parameter'] == [{'name': 'cluster-enabled', 'value': 'yes'}]


def test_memcached_standalone_cluster():
    out = render(xr({'engine': 'memcached', 'createReplicationGroup': False, 'createCluster': True, 'numCacheNodes': 2}))
    assert not fatal(out), fatal(out)
    assert 'replication-group' not in out['resources'] and not any(k.startswith('log-group') for k in out['resources'])
    cl = fp(out, 'cluster')
    assert cl['port'] == 11211 and cl['numCacheNodes'] == 2 and cl['transitEncryptionEnabled'] is True
    assert 'logDeliveryConfiguration' not in cl and cl['subnetGroupName'] == 'subnet-group-id'


def test_member_cluster_joins_replication_group():
    out = render(xr({'createCluster': True}))
    cl = out['resources']['cluster']
    assert cl['metadata']['annotations']['crossplane.io/external-name'] == 'example-sessions-member'
    assert cl['spec']['forProvider']['replicationGroupId'] == 'replication-group-id'
    assert 'engine' not in cl['spec']['forProvider']


def test_global_primary():
    out = render(xr({'createPrimaryGlobalReplicationGroup': True, 'nodeType': 'cache.r7g.large'}))
    g = fp(out, 'global-replication-group')
    assert g['primaryReplicationGroupId'] == 'replication-group-id' and g['globalReplicationGroupIdSuffix'] == 'example-sessions'
    assert 'tags' not in g and fp(out, 'replication-group')['description'] == 'Global replication group'


def test_deletion_policies():
    retain = render(xr())
    assert retain['resources']['replication-group']['spec']['managementPolicies'] == \
        ['Observe', 'Create', 'Update', 'LateInitialize']
    assert fp(render(xr(deletionPolicy='Delete')), 'replication-group')['finalSnapshotIdentifier'] == 'example-sessions-final'
    force = render(xr({'finalSnapshotIdentifier': 'keep-me'}, deletionPolicy='Force'))
    assert 'finalSnapshotIdentifier' not in fp(force, 'replication-group')
    assert force['resources']['replication-group']['spec']['managementPolicies'] == ['*']


TOKEN = {'authTokenSecretRef': {'name': 'tok', 'key': 'token'}}
TOKEN_SECRET = {'apiVersion': 'v1', 'kind': 'Secret', 'metadata': {'name': 'tok', 'namespace': 'default'},
                'data': {'token': 'czNjcmV0'}}


def test_baseline_guardrail():
    g = example('guardrail-baseline')
    cluster = CLUSTER + [g, TOKEN_SECRET]
    out = render(xr(TOKEN), cluster=cluster)
    assert not fatal(out), fatal(out)
    rg = fp(out, 'replication-group')
    assert rg['transitEncryptionEnabled'] is True and rg['atRestEncryptionEnabled'] == 'true'
    assert rg['multiAzEnabled'] is True and rg['automaticFailoverEnabled'] is True and rg['numCacheClusters'] == 2
    assert rg['autoMinorVersionUpgrade'] == 'true' and rg['snapshotRetentionLimit'] == 7
    assert rg['maintenanceWindow'] == 'sun:06:00-sun:07:00'
    assert out['xr']['status']['guardrails']['applied'] == ['cache-baseline']

    def rejected(x, *words):
        msgs = fatal(run(x, CACHE, cluster=cluster))
        assert msgs and all(w in msgs[0] for w in words), msgs

    rejected(xr(), 'spec.auth', 'authTokenSecretRef')                          # auth locked: no token
    rejected(xr(TOKEN, auth=False), 'spec.auth', 'cache-baseline')
    rejected(xr(TOKEN, highAvailability=False), 'spec.highAvailability')
    rejected(xr({**TOKEN, 'numCacheClusters': 1}), 'spec.highAvailability is locked')  # HA needs a replica
    rejected(xr({**TOKEN, 'transitEncryptionEnabled': False}), 'transitEncryption')
    rejected(xr({**TOKEN, 'transitEncryptionMode': 'preferred'}), 'aws.transitEncryptionMode')
    rejected(xr(TOKEN, engineVersion='5.0'), 'spec.engineVersion')
    rejected(xr(TOKEN, deletionPolicy='Force'), 'deletionPolicy')
    rejected(xr(engine='memcached'), 'spec.auth', 'memcached')


def test_org_tags_win_and_reserved_rejected():
    out = render(xr(tags={'team': 'a'}))
    for key in ('replication-group', 'security-group', 'subnet-group', 'log-group-slow-log'):
        assert fp(out, key)['tags']['xr-name'] == 'sessions'
    assert fatal(run(xr(tags={'managed-by': 'me'}), CACHE, cluster=CLUSTER))
    out = run(xr({'securityGroupTags': {'managed-by': 'me', 'tier': 'cache'}}), CACHE, cluster=CLUSTER)
    assert fp(out, 'security-group')['tags']['managed-by'] == 'crossplane' and fp(out, 'security-group')['tags']['tier'] == 'cache'


# --- root fields (spec.region, engine, ...) mapped to AWS; GCP side in test_cache_gcp_render.py ---------------

def test_root_fields_map_to_aws():
    rg = fp(render(xr(engine='redis', engineVersion='7.1', transitEncryption=False, highAvailability=True, replicas=2,
                      maintenanceWindow={'day': 'sunday', 'startTime': '23:30'})), 'replication-group')
    assert rg['engine'] == 'redis' and rg['engineVersion'] == '7.1' and rg['transitEncryptionEnabled'] is False
    assert rg['multiAzEnabled'] is True and rg['automaticFailoverEnabled'] is True and rg['numCacheClusters'] == 3
    assert rg['maintenanceWindow'] == 'sun:23:30-mon:00:30'
    rg = fp(render(xr(clusterMode=True, shards=3, replicas=1)), 'replication-group')
    assert rg['numNodeGroups'] == 3 and rg['replicasPerNodeGroup'] == 1 and 'numCacheClusters' not in rg


def test_root_parameters_create_a_group_merged_with_aws_parameters():
    out = render(xr({'parameters': [{'name': 'maxmemory-policy', 'value': 'noeviction'}]}, engineVersion='7.1',
                    parameters={'maxmemory-policy': 'allkeys-lru', 'timeout': '300'}))
    assert fp(out, 'parameter-group-redis7')['parameter'] == [{'name': 'timeout', 'value': '300'},
                                                              {'name': 'maxmemory-policy', 'value': 'noeviction'}]
    assert 'pick the parameter group family' in fatal(run(xr(parameters={'timeout': '300'}), CACHE, cluster=CLUSTER))[0]


def test_root_memcached_is_a_standalone_cluster():
    out = render(xr(engine='memcached', engineVersion='1.6'))
    assert 'replication-group' not in out['resources']
    cl = fp(out, 'cluster')
    assert cl['engine'] == 'memcached' and cl['engineVersion'] == '1.6.22' and cl['port'] == 11211
    assert 'no replicas' in fatal(run(xr(engine='memcached', replicas=1), CACHE, cluster=CLUSTER))[0]


def test_aws_field_wins_over_root():
    rg = fp(render(xr({'engineVersion': '7.1', 'region': 'eu-west-1'}, engineVersion='7.0')), 'replication-group')
    assert rg['engineVersion'] == '7.1' and rg['region'] == 'eu-west-1'


def test_high_availability_adds_one_replica_unless_set():
    assert fp(render(xr(highAvailability=True)), 'replication-group')['numCacheClusters'] == 2
    assert fp(render(xr(highAvailability=True, replicas=2)), 'replication-group')['numCacheClusters'] == 3
    assert fp(render(xr(highAvailability=True, clusterMode=True)), 'replication-group')['replicasPerNodeGroup'] == 1
    msg = fatal(run(xr({'numCacheClusters': 1}, highAvailability=True), CACHE, cluster=CLUSTER))
    assert 'needs at least one replica' in msg[0], msg


def test_auth_on_aws():
    rg = fp(render(xr(TOKEN, auth=True), cluster=CLUSTER + [TOKEN_SECRET]), 'replication-group')
    assert rg['authTokenSecretRef'] == {'name': 'tok', 'key': 'token'}
    assert fp(render(xr({'userGroupIds': ['ug-1']}, auth=True)), 'replication-group')['userGroupIds'] == ['ug-1']
    assert 'spec.auth: set aws.authTokenSecretRef' in fatal(run(xr(auth=True), CACHE, cluster=CLUSTER))[0]
    assert 'spec.auth: false' in fatal(run(xr(TOKEN, auth=False), CACHE, cluster=CLUSTER + [TOKEN_SECRET]))[0]


def test_root_transit_lock_binds_aws_field():
    g = example('guardrail-baseline')
    bad = fatal(run(xr({**TOKEN, 'transitEncryptionEnabled': False}), CACHE, cluster=CLUSTER + [g, TOKEN_SECRET]))
    assert 'spec.aws.transitEncryptionEnabled is False, but spec.transitEncryption is locked by Guardrail cache-baseline' in bad[0]
    assert fatal(run(xr(transitEncryption=False), CACHE, cluster=CLUSTER + [g]))


def test_portable_endpoint_status():
    st = render(example('minimal'))['xr']['status']
    assert st['endpoint'] == {'address': 'replication-group.cache', 'port': 6379}


def test_connection_secret_with_copied_auth_token():
    import base64
    token = {'apiVersion': 'v1', 'kind': 'Secret', 'metadata': {'name': 'tok', 'namespace': 'default'},
             'data': {'token': base64.b64encode(b's3cret').decode()}}
    out = render(xr({'authTokenSecretRef': {'name': 'tok', 'key': 'token'}}, replicas=1), cluster=CLUSTER + [token])
    sec = out['resources']['connection-secret']
    assert sec['metadata']['name'] == 'cache-sessions'
    data = {k: base64.b64decode(v).decode() for k, v in sec['data'].items()}
    assert data == {'CACHE_HOST': 'replication-group.cache', 'CACHE_PORT': '6379', 'CACHE_ENGINE': 'redis',
                    'CACHE_REGION': 'us-east-1', 'CACHE_TLS': 'true', 'CACHE_AUTH_TOKEN': 's3cret',
                    'CACHE_URL': 'rediss://:s3cret@replication-group.cache:6379'}
    assert 's3cret' not in str(out['xr'])


KEY = 'arn:aws:kms:us-east-1:111122223333:key/1234abcd-12ab-34cd-56ef-1234567890ab'


def test_encryption_key_on_aws():
    rg = fp(render(xr(encryptionKey={'aws': KEY, 'gcp': 'projects/p/locations/us-central1/keyRings/r/cryptoKeys/k'})),
            'replication-group')
    assert rg['kmsKeyId'] == KEY and rg['atRestEncryptionEnabled'] == 'true'
    assert 'spec.encryptionKey.aws: use the key ARN' in fatal(run(
        xr(encryptionKey={'aws': 'arn:aws:kms:us-east-1:111122223333:alias/x'}), CACHE, cluster=CLUSTER))[0]
    assert 'memcached has no at-rest encryption' in fatal(run(
        xr(engine='memcached', encryptionKey={'aws': KEY}), CACHE, cluster=CLUSTER))[0]
    assert 'this resource in eu-west-1' in fatal(run(xr(region='eu-west-1', encryptionKey={'aws': KEY}), CACHE, cluster=CLUSTER))[0]
