"""Render tests for Cache on GCP (no emulator: render only) and the root-field mapping on both clouds."""
from pathlib import Path

import pytest
import yaml

from harness import fatal, run

CACHE = 'registry.xrds.cache.Cache'
EX = Path('xrds/cache/examples')
API = 'platform.zcentric.com/v1alpha1'
NS = {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': 'default'}}
SETTINGS = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'xrd-registry-settings', 'namespace': 'crossplane-system'},
            'data': {'gcpProject': 'proj-1'}}
NETWORK = {'apiVersion': API, 'kind': 'NetworkLookup', 'metadata': {'name': 'main', 'namespace': 'default'},
           'status': {'conditions': [{'type': 'Ready', 'status': 'True'}], 'message': 'Found vpc-main',
                      'gcp': {'networkName': 'vpc-main', 'projectId': 'net-proj',
                              'networkId': 'projects/net-proj/global/networks/vpc-main'}}}
CLUSTER = [NS, SETTINGS, NETWORK]


def example(name):
    return yaml.safe_load((EX / f'{name}.yaml').read_text())


def xr(gcp=None, **spec):
    x = example('gcp-minimal')
    x['spec'].update(spec)
    if gcp is not None:
        x['spec']['gcp'] = gcp
    return x


def render(x, cluster=CLUSTER):
    return run(x, CACHE, cluster=cluster)


def only(out):
    assert not fatal(out), fatal(out)
    mrs = [k for k in out['resources'] if not k.startswith('service-connection-policy')]
    assert len(mrs) == 1, out['resources']
    return out['resources'][mrs[0]]


def test_minimal_redis_instance():
    r = only(render(example('gcp-minimal')))
    assert (r['apiVersion'], r['kind']) == ('redis.gcp.m.upbound.io/v1beta1', 'Instance')
    assert r['metadata']['annotations']['crossplane.io/external-name'] == 'example-sessions'
    fp = r['spec']['forProvider']
    assert fp['region'] == 'us-central1' and fp['project'] == 'proj-1' and fp['memorySizeGb'] == 1
    assert fp['authorizedNetwork'] == 'projects/net-proj/global/networks/vpc-main'
    assert fp['tier'] == 'STANDARD_HA' and fp['transitEncryptionMode'] == 'SERVER_AUTHENTICATION'  # module defaults
    assert fp['readReplicasMode'] == 'READ_REPLICAS_DISABLED' and fp['deletionProtection'] is True  # Retain
    assert fp['labels'] == {'managed-by': 'crossplane', 'xr-namespace': 'default', 'xr-name': 'sessions-gcp'}
    assert r['spec']['managementPolicies'] == ['Observe', 'Create', 'Update', 'LateInitialize']
    assert 'writeConnectionSecretToRef' not in r['spec']


@pytest.mark.parametrize('engine,cluster_mode,api,kind', [
    ('redis', True, 'redis.gcp.m.upbound.io/v1beta1', 'Cluster'),
    ('valkey', False, 'memorystore.gcp.m.upbound.io/v1beta1', 'Instance'),
    ('memcached', None, 'memcache.gcp.m.upbound.io/v1beta1', 'Instance')])
def test_engine_picks_product(engine, cluster_mode, api, kind):
    spec = {'engine': engine} | ({'clusterMode': cluster_mode} if cluster_mode is not None else {})
    r = only(render(xr({}, **spec)))
    assert (r['apiVersion'], r['kind']) == (api, kind)


def test_root_fields_map_per_product():
    common = {'engineVersion': '7.2', 'transitEncryption': True, 'highAvailability': True, 'replicas': 2,
              'parameters': {'maxmemory-policy': 'allkeys-lru'}, 'maintenanceWindow': {'day': 'sunday', 'startTime': '05:30'}}
    fp = only(render(xr({}, **common)))['spec']['forProvider']
    assert fp['redisVersion'] == 'REDIS_7_2' and fp['transitEncryptionMode'] == 'SERVER_AUTHENTICATION'
    assert fp['tier'] == 'STANDARD_HA' and fp['replicaCount'] == 2 and fp['readReplicasMode'] == 'READ_REPLICAS_ENABLED'
    assert fp['redisConfigs'] == {'maxmemory-policy': 'allkeys-lru'}
    assert fp['maintenancePolicy'] == {'weeklyMaintenanceWindow': [
        {'day': 'SUNDAY', 'startTime': {'hours': 5, 'minutes': 30, 'seconds': 0, 'nanos': 0}}]}

    fp = only(render(example('gcp-full')))['spec']['forProvider']  # valkey, cluster mode
    assert fp['location'] == 'us-central1' and fp['engineVersion'] == 'VALKEY_8_0' and fp['mode'] == 'CLUSTER'
    assert fp['transitEncryptionMode'] == 'SERVER_AUTHENTICATION' and fp['zoneDistributionConfig'] == {'mode': 'MULTI_ZONE'}
    assert fp['replicaCount'] == 1 and fp['shardCount'] == 3 and fp['engineConfigs'] == {'maxmemory-policy': 'allkeys-lru'}
    assert fp['desiredPscAutoConnections'] == [{'network': 'projects/net-proj/global/networks/vpc-main', 'projectId': 'proj-1'}]
    assert fp['maintenancePolicy']['weeklyMaintenanceWindow'][0] == {'day': 'SUNDAY', 'startTime': {'hours': 5, 'minutes': 0}}
    assert fp['persistenceConfig'] == {'mode': 'RDB', 'rdbConfig': {'rdbSnapshotPeriod': 'ONE_HOUR'}}
    assert fp['deletionProtectionEnabled'] is False  # Delete

    fp = only(render(xr({}, clusterMode=True, shards=2, replicas=1, highAvailability=False, transitEncryption=False)))['spec']['forProvider']
    assert fp['shardCount'] == 2 and fp['replicaCount'] == 1
    assert fp['zoneDistributionConfig'] == {'mode': 'SINGLE_ZONE'} and fp['transitEncryptionMode'] == 'TRANSIT_ENCRYPTION_MODE_DISABLED'
    assert fp['pscConfigs'] == [{'network': 'projects/net-proj/global/networks/vpc-main'}]

    fp = only(render(xr({}, engine='memcached', engineVersion='1.6', parameters={'max-item-size': '8388608'},
                        maintenanceWindow={'day': 'monday', 'startTime': '23:00'})))['spec']['forProvider']
    assert fp['memcacheVersion'] == 'MEMCACHE_1_6_15' and fp['memcacheParameters'] == {'params': {'max-item-size': '8388608'}}
    assert fp['nodeConfig'] == {'cpuCount': 1, 'memorySizeMb': 1024} and fp['displayName'] == 'example-sessions'
    assert fp['maintenancePolicy']['weeklyMaintenanceWindow'][0]['duration'] == '3600s'


def test_version_rule_and_exceptions():
    assert only(render(xr({}, engineVersion='6.x')))['spec']['forProvider']['redisVersion'] == 'REDIS_6_X'
    assert only(render(xr({}, engineVersion='6.2')))['spec']['forProvider']['redisVersion'] == 'REDIS_6_X'
    assert only(render(xr({}, engine='memcached', engineVersion='1.5')))['spec']['forProvider']['memcacheVersion'] == 'MEMCACHE_1_5'


def test_cloud_field_overrides_root():
    out = render(xr({'redis': {'redisVersion': 'REDIS_8_0', 'tier': 'BASIC'}}, engineVersion='7.2', highAvailability=True))
    fp = only(out)['spec']['forProvider']
    assert fp['redisVersion'] == 'REDIS_8_0' and fp['tier'] == 'BASIC' and 'replicaCount' not in fp  # module: BASIC has no replicas
    fp = only(render(xr({'redis': {'redisConfigs': {'maxmemory-policy': 'noeviction'}}},
                        parameters={'maxmemory-policy': 'allkeys-lru', 'notify-keyspace-events': 'Ex'})))['spec']['forProvider']
    assert fp['redisConfigs'] == {'maxmemory-policy': 'noeviction', 'notify-keyspace-events': 'Ex'}  # merged per key


@pytest.mark.parametrize('spec,message', [
    ({'clusterMode': True, 'engineVersion': '7.2'}, 'Redis Cluster has no version field'),
    ({'engine': 'memcached', 'transitEncryption': True}, 'spec.transitEncryption: true is not supported'),
    ({'engine': 'memcached', 'replicas': 1}, 'spec.replicas: memcached has no replicas'),
    ({'highAvailability': False, 'replicas': 1}, 'read replicas need STANDARD_HA'),
    ({'engineVersion': 'seven'}, 'expected "MAJOR.MINOR"')])
def test_rejects(spec, message):
    out = render(xr({}, **spec))
    assert out['resources'] == {} and message in fatal(out)[0]


def test_baseline_guardrail_binds_gcp():
    g = example('guardrail-baseline')
    fp = only(render(xr({}, clusterMode=True), cluster=CLUSTER + [g]))['spec']['forProvider']
    assert fp['transitEncryptionMode'] == 'TRANSIT_ENCRYPTION_MODE_SERVER_AUTHENTICATION'  # lock beats the module default
    bad = fatal(render(xr({'redisCluster': {'transitEncryptionMode': 'TRANSIT_ENCRYPTION_MODE_DISABLED'}}, clusterMode=True),
                       cluster=CLUSTER + [g]))
    assert 'spec.gcp.redisCluster.transitEncryptionMode' in bad[0] and 'spec.transitEncryption is locked' in bad[0]
    assert 'not supported' in fatal(render(xr({}, engine='memcached'), cluster=CLUSTER + [g]))[0]  # no TLS on memcache


def test_auth_string_goes_to_a_connection_secret():
    r = only(render(xr({'redis': {'authEnabled': True}})))
    assert r['spec']['writeConnectionSecretToRef'] == {'name': 'sessions-gcp-auth'}


def test_service_connection_policies():
    out = render(example('gcp-full'))
    pol = out['resources']['service-connection-policy-orders-valkey']['spec']['forProvider']
    assert pol['serviceClass'] == 'gcp-memorystore' and pol['location'] == 'us-central1' and pol['project'] == 'net-proj'
    assert pol['network'] == 'projects/net-proj/global/networks/vpc-main'
    assert pol['pscConfig'] == {'subnetworks': ['projects/net-proj/regions/us-central1/subnetworks/memorystore']}
    assert pol['labels']['managed-by'] == 'crossplane'


def test_waits_for_network_and_needs_one_for_psc_products():
    out = render(example('gcp-minimal'), cluster=[NS, SETTINGS])
    assert out['resources'] == {} and 'Waiting for NetworkLookup main' in out['xr']['status']['message']
    x = xr({}, clusterMode=True)
    del x['spec']['networkRef']
    assert 'networkRef (or gcp.redisCluster.network) is required' in fatal(render(x))[0]


def test_status_endpoints():
    first = render(example('gcp-minimal'))
    observed = {'instance': {**first['resources']['instance'], 'status': {'atProvider': {
        'id': 'projects/proj-1/locations/us-central1/instances/example-sessions', 'host': '10.0.0.3', 'port': 6379,
        'readEndpoint': '10.0.0.4', 'readEndpointPort': 6379}}}}
    st = run(example('gcp-minimal'), CACHE, observed=observed, cluster=CLUSTER)['xr']['status']
    assert st['endpoint'] == {'address': '10.0.0.3', 'port': 6379}
    assert st['readerEndpoint']['address'] == '10.0.0.4' and st['gcp']['host'] == '10.0.0.3'
