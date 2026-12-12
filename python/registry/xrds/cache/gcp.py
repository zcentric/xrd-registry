"""GCP rendering for Cache. Mirrors terraform-google-modules/memorystore/google 16.4.1: the root module
(Memorystore for Redis) and the redis-cluster, valkey and memcache submodules, one per product.

common.gcp_product picks the product from spec.engine / spec.clusterMode; the root fields are already
mapped into c.cloud_spec[<product>] (core/common.py). managementPolicies and providerConfigRef are set
by RegistryComposite afterwards.
"""
from registry.core.base import plain

from . import common, maintenance

REDIS = 'redis.gcp.m.upbound.io/v1beta1'
MEMCACHE = 'memcache.gcp.m.upbound.io/v1beta1'
MEMORYSTORE = 'memorystore.gcp.m.upbound.io/v1beta1'
NETCONN = 'networkconnectivity.gcp.m.upbound.io/v1beta1'

# Module variable defaults per product (camelCased). Never in the schema: Guardrails must see unset as unset.
MODULE_DEFAULTS = {
    'redis': {'authEnabled': False, 'memorySizeGb': 1, 'readReplicasMode': 'READ_REPLICAS_DISABLED',
              'tier': 'STANDARD_HA', 'transitEncryptionMode': 'SERVER_AUTHENTICATION'},
    'redisCluster': {'authorizationMode': 'AUTH_MODE_DISABLED', 'replicaCount': 0, 'shardCount': 3,
                     'transitEncryptionMode': 'TRANSIT_ENCRYPTION_MODE_DISABLED', 'zoneDistributionConfigMode': 'MULTI_ZONE'},
    'valkey': {'authorizationMode': 'AUTH_DISABLED', 'engineVersion': 'VALKEY_8_0', 'replicaCount': 0, 'shardCount': 3,
               'transitEncryptionMode': 'TRANSIT_ENCRYPTION_DISABLED', 'zoneDistributionConfigMode': 'MULTI_ZONE'},
    'memcache': {'cpuCount': 1, 'memorySizeMb': 1024, 'nodeCount': 1},
}


def _clean(d):
    """Drop None and empty containers recursively (TF null / absent block)."""
    if isinstance(d, dict):
        out = {k: _clean(v) for k, v in d.items() if v is not None}
        return {k: v for k, v in out.items() if v not in ({}, [])}
    if isinstance(d, list):
        return [_clean(v) for v in d]
    return d


def _strings(m):
    """Engine configs are map[string]string on the MRs (the module types some as numbers)."""
    return {k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in (m or {}).items()} or None


def _text(v) -> str:
    """A connection detail value (bytes, possibly wrapped by function-pythonic) as text."""
    raw = v if isinstance(v, (bytes, str)) else getattr(v, '_value', v)
    return raw.decode() if isinstance(raw, bytes) else str(raw)


def _start(h=None, m=None, s=None, n=None):
    """MR startTime; the cluster/valkey modules take the parts as strings."""
    return {k: None if v is None else int(v) for k, v in (('hours', h), ('minutes', m), ('seconds', s), ('nanos', n))}


def _start_of(st):
    return _start(st.get('hours'), st.get('minutes'), st.get('seconds'), st.get('nanos'))


def _persistence(pc, rdb_only_when_mode=False):
    """redis-cluster sends rdb/aof config only for its mode; valkey whenever given."""
    if not pc:
        return None
    mode = pc.get('mode')
    rdb, aof = pc.get('rdbConfig'), pc.get('aofConfig')
    if rdb_only_when_mode:
        rdb, aof = (rdb if mode == 'RDB' else None), (aof if mode == 'AOF' else None)
    return {'mode': mode, 'rdbConfig': rdb, 'aofConfig': aof}


def _network(c, s, product):
    """The network from spec.networkRef, as {id, name, project}; {} without a ref. None = waiting."""
    ref = c.effective.get('networkRef')
    if not ref:
        return {}
    st = c.require('NetworkLookup', ref['name'])
    if st is None:
        return None
    net = st.get('gcp') or {}
    if not net.get('networkId'):
        raise ValueError(f'spec.networkRef: NetworkLookup {ref["name"]} has no GCP network (is it a provider: gcp lookup?)')
    return {'id': net['networkId'], 'name': net.get('networkName'), 'project': net.get('projectId')}


def compose(c):
    p = common.gcp_product(c.effective)
    s = {**MODULE_DEFAULTS[p], **{k: v for k, v in (c.cloud_spec.get(p) or {}).items() if v is not None}}
    name = c.effective['name']
    project = c.setting('gcpProject')
    retain = c.deletion_policy == 'Retain'
    net = _network(c, s, p)
    if net is None:
        return  # base keeps live resources and reports the dependency

    def mr(key, kind, api, for_provider, external=name):
        r = c.resources[key](kind, api)
        r.spec.forProvider = _clean({'project': project, **for_provider, 'labels': dict(c.tags)})
        r.metadata.annotations['crossplane.io/external-name'] = external
        return r

    if p == 'redis':
        ha = s['tier'] == 'STANDARD_HA'
        mp = s.get('maintenancePolicy')
        r = mr('instance', 'Instance', REDIS, {
            'region': s.get('region'), 'tier': s['tier'],
            'replicaCount': s.get('replicaCount') if ha else None,
            'readReplicasMode': s['readReplicasMode'] if ha else None,
            'memorySizeGb': s['memorySizeGb'], 'connectMode': s.get('connectMode'),
            'locationId': s.get('locationId'), 'alternativeLocationId': s.get('alternativeLocationId'),
            'authorizedNetwork': s.get('authorizedNetwork') or net.get('id'),
            'customerManagedKey': s.get('customerManagedKey'), 'redisVersion': s.get('redisVersion'),
            'redisConfigs': _strings(s.get('redisConfigs')), 'displayName': s.get('displayName'),
            'reservedIpRange': s.get('reservedIpRange'), 'secondaryIpRange': s.get('secondaryIpRange'),
            'authEnabled': s['authEnabled'], 'transitEncryptionMode': s['transitEncryptionMode'],
            'maintenancePolicy': mp and {'description': mp.get('description'), 'weeklyMaintenanceWindow': [
                {'day': mp['day'], 'startTime': _start_of(mp['startTime'])}]},
            'persistenceConfig': s.get('persistenceConfig'),
            'deletionProtection': retain})
        # the provider's connection details carry the generated AUTH string and the server CA: they reach
        # the app through the connection Secret, never the status
        r.spec.writeConnectionSecretToRef = {'name': f'{c.xr_name}-gcp-instance'}

    elif p == 'memcache':
        mp = s.get('maintenancePolicy')
        r = mr('instance', 'Instance', MEMCACHE, {
            'name': name, 'region': s.get('region'), 'zones': s.get('zones'), 'memcacheVersion': s.get('memcacheVersion'),
            'authorizedNetwork': s.get('authorizedNetwork') or net.get('id'), 'nodeCount': s['nodeCount'],
            'displayName': s.get('displayName') or name,
            'nodeConfig': {'cpuCount': s['cpuCount'], 'memorySizeMb': s['memorySizeMb']},
            'memcacheParameters': {'params': _strings(s['params'])} if s.get('params') is not None else None,
            'maintenancePolicy': mp and {'weeklyMaintenanceWindow': [
                {'day': mp['day'], 'duration': mp['duration'],
                 'startTime': _start_of(mp['startTime'])}]},
            'deletionProtection': retain})

    elif p == 'redisCluster':
        networks = s.get('network') or ([net['id']] if net else None)
        if not networks:
            raise ValueError('spec.networkRef (or gcp.redisCluster.network) is required for GCP Redis Cluster')
        w = s.get('weeklyMaintenanceWindow')
        zone_mode = s['zoneDistributionConfigMode']
        role = s.get('clusterRole')
        r = mr('cluster', 'Cluster', REDIS, {
            'region': s.get('region'), 'shardCount': s['shardCount'], 'replicaCount': s['replicaCount'],
            'transitEncryptionMode': s['transitEncryptionMode'], 'authorizationMode': s['authorizationMode'],
            'nodeType': s.get('nodeType'), 'redisConfigs': _strings(s.get('redisConfigs')),
            'deletionProtectionEnabled': retain, 'kmsKey': s.get('kmsKey'),
            'pscConfigs': [{'network': n} for n in networks],
            'zoneDistributionConfig': {'mode': zone_mode,
                                       'zone': s.get('zoneDistributionConfigZone') if zone_mode == 'SINGLE_ZONE' else None},
            'maintenancePolicy': w and {'weeklyMaintenanceWindow': [
                {'day': w.get('dayOfTheWeek', 'DAY_OF_WEEK_UNSPECIFIED'),
                 'startTime': _start(w.get('hours'), w.get('minutes'), w.get('seconds'), w.get('nanos'))}]},
            'persistenceConfig': _persistence(s.get('persistenceConfig'), rdb_only_when_mode=True),
            'crossClusterReplicationConfig': role and {
                'clusterRole': role,
                'primaryCluster': {'cluster': s.get('primaryCluster')} if role == 'SECONDARY' else None,
                'secondaryClusters': [{'cluster': x} for x in s.get('secondaryClusters') or []] if role == 'PRIMARY' else None}})
        _policies(c, s, mr, 'gcp-memorystore-redis', s.get('region'), project)

    else:  # valkey
        network = s.get('network') or net.get('name')
        network_project = s.get('networkProject') or net.get('project') or project
        if not network:
            raise ValueError('spec.networkRef (or gcp.valkey.network) is required for GCP Memorystore for Valkey')
        if not (network_project and project):
            raise ValueError('the registry setting gcpProject (chart value gcp.project) is required for Valkey')
        w = (s.get('weeklyMaintenanceWindow') or [None])[0]
        zone_mode = s['zoneDistributionConfigMode']
        role = s.get('instanceRole')
        backup = s.get('automatedBackupConfig')
        r = mr('instance', 'Instance', MEMORYSTORE, {
            'location': s.get('location'), 'shardCount': s['shardCount'], 'engineVersion': s['engineVersion'],
            'mode': s.get('mode'), 'maintenanceVersion': s.get('maintenanceVersion'),
            'desiredPscAutoConnections': [{'network': f'projects/{network_project}/global/networks/{network}',
                                           'projectId': project}],
            'replicaCount': s['replicaCount'], 'nodeType': s.get('nodeType'),
            'transitEncryptionMode': s['transitEncryptionMode'], 'authorizationMode': s['authorizationMode'],
            'engineConfigs': _strings(s.get('engineConfigs')),
            'zoneDistributionConfig': {'mode': zone_mode,
                                       'zone': s.get('zoneDistributionConfigZone') if zone_mode == 'SINGLE_ZONE' else None},
            'deletionProtectionEnabled': retain,
            'persistenceConfig': _persistence(s.get('persistenceConfig')),
            'kmsKey': s.get('kmsKey'), 'serverCaMode': s.get('serverCaMode'), 'serverCaPool': s.get('serverCaPool'),
            'managedBackupSource': {'backup': s['managedBackupSource']} if s.get('managedBackupSource') else None,
            'gcsSource': {'uris': [u.strip() for u in s['gcsSource'].split(',')]} if s.get('gcsSource') else None,
            'automatedBackupConfig': backup and {'retention': backup['retention'],
                                                 'fixedFrequencySchedule': {'startTime': {'hours': int(backup['startTime'])}}},
            'maintenancePolicy': w and {'weeklyMaintenanceWindow': [
                {'day': w.get('dayOfWeek'), 'startTime': _start(w.get('startTimeHour'), w.get('startTimeMinutes'),
                                                                w.get('startTimeSeconds'), w.get('startTimeNanos'))}]},
            'crossInstanceReplicationConfig': role and {
                'instanceRole': role,
                'primaryInstance': {'instance': s.get('primaryInstance')} if role == 'SECONDARY' else None,
                'secondaryInstances': [{'instance': x} for x in s.get('secondaryInstance') or []] if role == 'PRIMARY' else None}})
        s = {**s, 'networkName': network, 'networkProject': network_project}
        _policies(c, s, mr, 'gcp-memorystore', s.get('location'), network_project)

    maintenance.gcp(c, p, s, r, project, s.get('location') if p == 'valkey' else s.get('region'))
    endpoint, reader = _publish_status(c, p, r)
    observed = c.request.observed.resources
    details = {str(k): _text(v) for k, v in observed['instance'].connection_details} \
        if p == 'redis' and 'instance' in observed else {}
    tls = s['transitEncryptionMode'] not in ('DISABLED', 'TRANSIT_ENCRYPTION_MODE_DISABLED', 'TRANSIT_ENCRYPTION_DISABLED') \
        if p != 'memcache' else False
    engine = {'memcache': 'memcached', 'valkey': 'valkey'}.get(p, 'redis')
    region = s.get('location') if p == 'valkey' else s.get('region')
    c.publish_connection(common.connection(engine, region, tls, endpoint, reader,
                                           details.get('attribute.auth_string') or None,
                                           details.get('server_ca_certs_0_cert') or None), required=('CACHE_HOST',))


def _policies(c, s, mr, service_class, region, project):
    """service_connection_policies: one ServiceConnectionPolicy per entry, created before the cluster needs it."""
    for key, pol in (s.get('serviceConnectionPolicies') or {}).items():
        np = pol.get('networkProject') or project
        network = pol.get('networkName') or s.get('networkName')
        mr(f'service-connection-policy-{key}', 'ServiceConnectionPolicy', NETCONN, {
            'project': np, 'location': region, 'serviceClass': service_class, 'description': pol.get('description'),
            'network': f'projects/{np}/global/networks/{network}',
            'pscConfig': {'subnetworks': [f'projects/{np}/regions/{region}/subnetworks/{x}' for x in pol['subnetNames']],
                          'limit': None if pol.get('limit') is None else str(pol['limit'])}}, external=key)
        c.resources[f'service-connection-policy-{key}'].spec.forProvider.labels = {**dict(c.tags), **(pol.get('labels') or {})}


def _publish_status(c, product, r):
    """status.gcp: the module's outputs, camelCased; status.endpoint/readerEndpoint: the portable ones."""
    ap = plain(r.observed.status.atProvider) or {}
    out, endpoint, reader = {'id': ap.get('id')}, None, None
    if product == 'redis':
        out.update(host=ap.get('host'), port=ap.get('port'), readEndpoint=ap.get('readEndpoint'),
                   region=ap.get('region'), currentLocationId=ap.get('currentLocationId'),
                   persistenceIamIdentity=ap.get('persistenceIamIdentity'), serverCaCerts=ap.get('serverCaCerts'))
        if ap.get('host'):
            endpoint = {'address': ap['host'], 'port': ap.get('port')}
        if ap.get('readEndpoint'):
            reader = {'address': ap['readEndpoint'], 'port': ap.get('readEndpointPort') or ap.get('port')}
    elif product == 'memcache':
        out.update(region=ap.get('region'), nodes=ap.get('memcacheNodes'), discovery=ap.get('discoveryEndpoint'))
        if ap.get('discoveryEndpoint'):
            host, _, port = ap['discoveryEndpoint'].rpartition(':')
            endpoint = {'address': host or port, 'port': int(port) if host and port.isdigit() else 11211}
    else:
        eps = ap.get('discoveryEndpoints') or []
        out.update(discoveryEndpoints=eps)
        if product == 'redisCluster':
            out.update(pscConnections=ap.get('pscConnections'))
        else:
            out.update(endpoints=ap.get('endpoints'), pscAutoConnection=ap.get('pscAutoConnections'))
        if eps and eps[0].get('address'):
            endpoint = {'address': eps[0]['address'], 'port': eps[0].get('port')}
    for key, value in out.items():
        if value not in (None, [], {}):
            c.status.gcp[key] = value
    endpoint = endpoint and {k: v for k, v in endpoint.items() if v is not None}
    reader = reader and {k: v for k, v in reader.items() if v is not None}
    if endpoint:
        c.status.endpoint = endpoint
    if reader:
        c.status.readerEndpoint = reader
    return endpoint, reader
