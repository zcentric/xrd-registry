"""Cache root fields -> cloud fields. The approved mapping: docs/superpowers/specs/2026-12-12-cache-common-fields-design.md.

entries(effective) is called by RegistryComposite (COMMON hook); core/common.py fills the cloud block,
where a cloud field the consumer set wins. Root values a product cannot honour raise ValueError (InvalidSpec).
"""
import re

from registry.core.keys import key_for

DAYS = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')


def gcp_product(eff: dict) -> str:
    """The gcp sub-block (= Memorystore product) the root engine/clusterMode pick."""
    engine = eff.get('engine') or 'redis'
    if engine == 'memcached':
        return 'memcache'
    if engine == 'valkey':
        return 'valkey'
    return 'redisCluster' if eff.get('clusterMode') else 'redis'


def _major_minor(version: str, field='engineVersion') -> tuple[str, str]:
    m = re.fullmatch(r'(\d+)\.(\d+|x)(?:\.\d+)?', str(version))
    if not m:
        raise ValueError(f'spec.{field} {version!r}: expected "MAJOR.MINOR", e.g. "7.2"')
    return m.group(1), m.group(2)


def aws_version(engine: str, version: str) -> str:
    if engine == 'memcached' and re.fullmatch(r'\d+\.\d+', version):
        return {'1.6': '1.6.22'}.get(version, version)  # ElastiCache wants the full memcached version
    return version


def gcp_version(product: str, version: str) -> str:
    major, minor = _major_minor(version)
    if product == 'redis':
        return 'REDIS_6_X' if major == '6' else f'REDIS_{major}_{minor}'
    if product == 'valkey':
        return f'VALKEY_{major}_{minor}'
    if product == 'memcache':
        return 'MEMCACHE_1_6_15' if (major, minor) == ('1', '6') else f'MEMCACHE_{major}_{minor}'
    raise ValueError('spec.engineVersion: GCP Memorystore for Redis Cluster has no version field; leave it unset')


def parameter_family(engine: str, version: str) -> str:
    """ElastiCache parameter group family: redis7, redis6.x, redis5.0, valkey8, memcached1.6."""
    major, minor = _major_minor(version)
    if engine == 'memcached':
        return f'memcached{major}.{minor}'
    if engine == 'valkey':
        return f'valkey{major}'
    return f'redis{major}' if int(major) >= 7 else 'redis6.x' if major == '6' else f'redis{major}.{minor}'


def _window(mw: dict) -> tuple[str, int, int]:
    hours, minutes = (int(x) for x in mw['startTime'].split(':'))
    return mw['day'], hours, minutes


def aws_window(mw: dict) -> str:
    """{day: sunday, startTime: "05:00"} -> "sun:05:00-sun:06:00" (one hour, wraps to the next day)."""
    day, h, m = _window(mw)
    end_day = DAYS[(DAYS.index(day) + 1) % 7] if h == 23 else day
    return f'{day[:3]}:{h:02d}:{m:02d}-{end_day[:3]}:{(h + 1) % 24:02d}:{m:02d}'


def _aws(eff: dict) -> list[tuple]:
    engine = (eff.get('aws') or {}).get('engine') or eff.get('engine') or 'redis'
    memcached = engine == 'memcached'
    cluster = eff.get('clusterMode')
    out = []

    def put(path, value, root):
        out.append((path, value, root))

    if 'region' in eff:
        put('region', eff['region'], 'region')
    if 'engine' in eff:
        put('engine', eff['engine'], 'engine')
        if eff['engine'] == 'memcached':  # memcached is a standalone cluster in the module
            put('createReplicationGroup', False, 'engine')
            put('createCluster', True, 'engine')
    if 'engineVersion' in eff:
        put('engineVersion', aws_version(engine, eff['engineVersion']), 'engineVersion')
    if 'transitEncryption' in eff:
        put('transitEncryptionEnabled', eff['transitEncryption'], 'transitEncryption')
    if 'highAvailability' in eff:
        put('multiAzEnabled', eff['highAvailability'], 'highAvailability')
        put('automaticFailoverEnabled', eff['highAvailability'], 'highAvailability')
        if eff['highAvailability'] and 'replicas' not in eff and not memcached:  # failover needs a replica: one by default
            put('replicasPerNodeGroup' if cluster else 'numCacheClusters', 1 if cluster else 2, 'highAvailability')
    key = key_for(eff, 'aws', eff.get('region') or (eff.get('aws') or {}).get('region'), aliases=False)
    if key:
        if memcached:
            raise ValueError('spec.encryptionKey.aws: memcached has no at-rest encryption on ElastiCache')
        put('atRestEncryptionEnabled', True, 'encryptionKey.aws')
        put('kmsKeyArn', key, 'encryptionKey.aws')
    if 'auth' in eff:
        own = eff.get('aws') or {}
        on = bool(own.get('authTokenSecretRef') or own.get('userGroupIds'))
        if eff['auth'] and memcached:
            raise ValueError('spec.auth: memcached has no AUTH on ElastiCache')
        if eff['auth'] and not on:
            raise ValueError('spec.auth: set aws.authTokenSecretRef (an AUTH token) or aws.userGroupIds (RBAC users)')
        if not eff['auth'] and on:
            raise ValueError('spec.auth: false, but aws.authTokenSecretRef / aws.userGroupIds turn AUTH on')
    if 'replicas' in eff:
        if memcached:
            raise ValueError('spec.replicas: memcached has no replicas (size it with aws.numCacheNodes)')
        if cluster:
            put('replicasPerNodeGroup', eff['replicas'], 'replicas')
        else:
            put('numCacheClusters', eff['replicas'] + 1, 'replicas')
    if 'clusterMode' in eff:
        if memcached and cluster:
            raise ValueError('spec.clusterMode: memcached has no cluster mode')
        put('clusterModeEnabled', cluster, 'clusterMode')
    if 'shards' in eff:
        put('numNodeGroups', eff['shards'], 'shards')
    if 'maintenanceWindow' in eff:
        put('maintenanceWindow', aws_window(eff['maintenanceWindow']), 'maintenanceWindow')
    if eff.get('applyUpdatesInMaintenanceWindow') and not memcached:
        put('autoMinorVersionUpgrade', True, 'applyUpdatesInMaintenanceWindow')
    if eff.get('parameters'):
        put('createParameterGroup', True, 'parameters')
        version = (eff.get('aws') or {}).get('engineVersion') or eff.get('engineVersion')
        if version and not (eff.get('aws') or {}).get('parameterGroupFamily'):
            put('parameterGroupFamily', parameter_family(engine, version), 'parameters')
        elif not (eff.get('aws') or {}).get('parameterGroupFamily'):
            raise ValueError('spec.parameters needs spec.engineVersion (or aws.parameterGroupFamily) '
                             'to pick the parameter group family')
        # parameters is a {name, value} list on AWS: merged by name in aws.py, cloud entries win
    return out


TLS = {'redis': ('SERVER_AUTHENTICATION', 'DISABLED'),
       'redisCluster': ('TRANSIT_ENCRYPTION_MODE_SERVER_AUTHENTICATION', 'TRANSIT_ENCRYPTION_MODE_DISABLED'),
       'valkey': ('SERVER_AUTHENTICATION', 'TRANSIT_ENCRYPTION_DISABLED')}
CONFIGS = {'redis': 'redisConfigs', 'redisCluster': 'redisConfigs', 'valkey': 'engineConfigs', 'memcache': 'params'}
NAMES = {'redis': 'Memorystore for Redis', 'redisCluster': 'Memorystore for Redis Cluster',
         'valkey': 'Memorystore for Valkey', 'memcache': 'Memorystore for Memcached'}


def _gcp(eff: dict) -> list[tuple]:
    p = gcp_product(eff)
    out = []

    def put(path, value, root):
        out.append((f'{p}.{path}', value, root))

    def reject(root, why):
        raise ValueError(f'spec.{root}: {why} on GCP {NAMES[p]}')

    if 'region' in eff:
        put('location' if p == 'valkey' else 'region', eff['region'], 'region')
    if 'engineVersion' in eff:
        put({'redis': 'redisVersion', 'valkey': 'engineVersion', 'memcache': 'memcacheVersion'}.get(p, ''),
            gcp_version(p, eff['engineVersion']), 'engineVersion')
    if 'transitEncryption' in eff:
        if p == 'memcache':
            if eff['transitEncryption']:
                reject('transitEncryption', 'true is not supported (no TLS; set by you or locked by a Guardrail)')
        else:
            put('transitEncryptionMode', TLS[p][0 if eff['transitEncryption'] else 1], 'transitEncryption')
    replicas = eff.get('replicas')
    if replicas is not None and p == 'memcache':
        reject('replicas', 'memcached has no replicas (size it with gcp.memcache.nodeCount)')
    if 'highAvailability' in eff and p != 'memcache':  # memcache spreads nodes across zones itself
        ha = eff['highAvailability']
        if p == 'redis':
            if not ha and replicas:
                reject('highAvailability', 'false with replicas > 0 is not possible (read replicas need STANDARD_HA)')
            put('tier', 'STANDARD_HA' if ha else 'BASIC', 'highAvailability')
        else:
            put('zoneDistributionConfigMode', 'MULTI_ZONE' if ha else 'SINGLE_ZONE', 'highAvailability')
            if ha and replicas is None:  # a zone failure needs a replica to fail over to: one by default
                put('replicaCount', 1, 'highAvailability')
    key = key_for(eff, 'gcp', eff.get('region'))
    if key:
        if p == 'memcache':
            reject('encryptionKey.gcp', 'customer-managed keys are not supported')
        put('customerManagedKey' if p == 'redis' else 'kmsKey', key, 'encryptionKey.gcp')
    if 'auth' in eff:
        if p == 'memcache':
            if eff['auth']:
                reject('auth', 'true is not supported (no AUTH; set by you or locked by a Guardrail)')
        else:
            put(*{'redis': ('authEnabled', eff['auth']),
                  'redisCluster': ('authorizationMode', 'AUTH_MODE_IAM_AUTH' if eff['auth'] else 'AUTH_MODE_DISABLED'),
                  'valkey': ('authorizationMode', 'IAM_AUTH' if eff['auth'] else 'AUTH_DISABLED')}[p], 'auth')
    if replicas is not None:
        put('replicaCount', replicas, 'replicas')
        if p == 'redis' and replicas > 0:
            put('readReplicasMode', 'READ_REPLICAS_ENABLED', 'replicas')
            if 'highAvailability' not in eff:
                put('tier', 'STANDARD_HA', 'replicas')
    if eff.get('clusterMode') and p == 'memcache':
        reject('clusterMode', 'memcached has no cluster mode')
    if p == 'valkey' and 'clusterMode' in eff:
        put('mode', 'CLUSTER' if eff['clusterMode'] else 'CLUSTER_DISABLED', 'clusterMode')
    if 'shards' in eff and p in ('redisCluster', 'valkey'):
        put('shardCount', eff['shards'], 'shards')
    for key, value in (eff.get('parameters') or {}).items():
        put(f'{CONFIGS[p]}.{key}', value, f'parameters.{key}')
    if 'maintenanceWindow' in eff:
        day, h, m = _window(eff['maintenanceWindow'])
        if p == 'redis':
            put('maintenancePolicy', {'day': day.upper(), 'startTime': {'hours': h, 'minutes': m, 'seconds': 0, 'nanos': 0}},
                'maintenanceWindow')
        elif p == 'memcache':
            put('maintenancePolicy', {'day': day.upper(), 'duration': '3600s',
                                      'startTime': {'hours': h, 'minutes': m, 'seconds': 0, 'nanos': 0}}, 'maintenanceWindow')
        elif p == 'redisCluster':
            put('weeklyMaintenanceWindow', {'dayOfTheWeek': day.upper(), 'hours': str(h), 'minutes': str(m)},
                'maintenanceWindow')
        else:
            put('weeklyMaintenanceWindow', [{'dayOfWeek': day.upper(), 'startTimeHour': str(h), 'startTimeMinutes': str(m)}],
                'maintenanceWindow')
    return out


def entries(eff: dict) -> list[tuple]:
    return {'aws': _aws, 'gcp': _gcp}[eff['provider']](eff)


def connection(engine: str, region: str, tls: bool, endpoint: dict | None, reader: dict | None,
               token: str | None = None, ca_cert: str | None = None) -> dict:
    """The app-facing connection Secret keys, the same on every cloud (USAGE.md "Connection Secret")."""
    from urllib.parse import quote
    endpoint, reader = endpoint or {}, reader or {}
    whole = lambda p: int(p) if isinstance(p, float) and p.is_integer() else p  # noqa: E731  (JSON numbers arrive as floats)
    host, port = endpoint.get('address'), whole(endpoint.get('port'))
    url = None
    if host:
        if engine == 'memcached':
            url = f'memcached://{host}:{port}'
        else:
            auth = f':{quote(token, safe="")}@' if token else ''
            url = f'{"rediss" if tls else "redis"}://{auth}{host}:{port}'
    return {'CACHE_HOST': host, 'CACHE_PORT': port, 'CACHE_READER_HOST': reader.get('address'),
            'CACHE_READER_PORT': whole(reader.get('port')), 'CACHE_ENGINE': engine, 'CACHE_REGION': region,
            'CACHE_TLS': tls, 'CACHE_AUTH_TOKEN': token, 'CACHE_CA_CERT': ca_cert, 'CACHE_URL': url}
