"""GCP rendering for Database: terraform-google-modules/sql-db/google 28.4.0, submodules postgresql (spec.gcp.postgresql)
and mysql (spec.gcp.mysql), resource by resource (main.tf + read_replica.tf).

common.gcp_block picks the block from spec.engine; root fields are already mapped into it. managementPolicies and
providerConfigRef are set by RegistryComposite afterwards. Design: docs/superpowers/specs/2026-12-12-database-design.md.
"""
from registry.core.base import plain

from . import common
from .aws import _url
from .credentials import Credentials

SQL = 'sql.gcp.m.upbound.io/v1beta1'
CLOUDPLATFORM = 'cloudplatform.gcp.m.upbound.io/v1beta1'

_SHARED = {
    'activationPolicy': 'ALWAYS', 'connectorEnforcement': False, 'dataCacheEnabled': False, 'databaseVersion': '',
    'dbCharset': '', 'dbCollation': '', 'dbName': 'default', 'diskAutoresize': True, 'diskAutoresizeLimit': 0,
    'diskSize': 10, 'diskType': 'PD_SSD', 'enableDataplexIntegration': False, 'enableDefaultDb': True,
    'enableDefaultUser': True, 'enableGoogleMlIntegration': False, 'enableRandomPasswordSpecial': False,
    'maintenanceWindowDay': 1, 'maintenanceWindowHour': 23, 'maintenanceWindowUpdateTrack': 'canary',
    'pricingPlan': 'PER_USE', 'readReplicaDeletionProtection': False, 'readReplicaDeletionProtectionEnabled': False,
    'readReplicaNameSuffix': '', 'retainBackupsOnDelete': False, 'userName': 'default'}
# deletionProtection / deletionProtectionEnabled come from deletionPolicy (Retain: on), not the module defaults.
MODULE_DEFAULTS = {
    'postgresql': {**_SHARED, 'availabilityType': 'ZONAL', 'instanceType': 'CLOUD_SQL_INSTANCE', 'tier': 'db-f1-micro'},
    'mysql': {**_SHARED, 'availabilityType': 'REGIONAL', 'tier': 'db-n1-standard-1', 'replicaDatabaseVersion': '',
              'userHost': '%'},
}


def _clean(d):
    """Drop None and empty dicts recursively (TF null / absent block)."""
    if isinstance(d, dict):
        out = {k: _clean(v) for k, v in d.items() if v is not None}
        return {k: v for k, v in out.items() if v != {}}
    if isinstance(d, list):
        return [_clean(v) for v in d]
    return d


def _network(c):
    """networkId from spec.networkRef; '' without a ref; None = waiting."""
    ref = c.effective.get('networkRef')
    if not ref:
        return ''
    st = c.require('NetworkLookup', ref['name'])
    if st is None:
        return None
    net = (st.get('gcp') or {}).get('networkId')
    if not net:
        raise ValueError(f'spec.networkRef: NetworkLookup {ref["name"]} has no GCP network (is it a provider: gcp lookup?)')
    return net


def _ip(ipc, private_network, replica=False):
    ipc = dict(ipc or {})
    if private_network and not ipc.get('privateNetwork'):
        ipc['privateNetwork'] = private_network
    if not ipc:
        return None
    psc = ipc.pop('pscEnabled', None)
    consumers = ipc.pop('pscAllowedConsumerProjects', None)
    out = {**ipc, 'enablePrivatePathForGoogleCloudServices': ipc.get('enablePrivatePathForGoogleCloudServices', False)}
    if psc:
        out['pscConfig'] = [{'pscEnabled': True, 'allowedConsumerProjects': consumers}]
    if replica:
        out.pop('serverCaPool', None)
        out.pop('customSubjectAlternativeNames', None)
    return out


def _insights(ic):
    if ic is None:
        return None
    return {'queryInsightsEnabled': True, 'enhancedQueryInsightsEnabled': ic.get('enhancedQueryInsightsEnabled', False),
            'queryPlansPerMinute': ic.get('queryPlansPerMinute', 5), 'queryStringLength': ic.get('queryStringLength', 1024),
            'recordApplicationTags': ic.get('recordApplicationTags', False),
            'recordClientAddress': ic.get('recordClientAddress', False)}


def _final_backup(fb):
    if fb is None:
        return None
    on = fb.get('enabled', False)
    return {'enabled': on, 'retentionDays': fb.get('retentionDays') if on else None}


def _pool(pc):
    if pc is None:
        return None
    return [{'connectionPoolingEnabled': pc.get('enabled'), 'flags': pc.get('flags') or []}]


def compose(c):
    block = common.gcp_block(c.effective)
    mysql = block == 'mysql'
    raw = {k: v for k, v in (c.cloud_spec.get(block) or {}).items() if v is not None}
    s = {**MODULE_DEFAULTS[block], **raw}
    name = c.effective['name']
    region = c.cloud_spec.get('region') or 'us-central1'
    project = c.setting('gcpProject')  # None: the ProviderConfig's project
    engine = 'mysql' if mysql else 'postgres'
    port = 3306 if mysql else 5432
    dp = c.deletion_policy
    retain = dp == 'Retain'

    for field in ('deletionProtection', 'deletionProtectionEnabled'):
        if raw.get(field) is not None and raw[field] != retain:
            raise ValueError(f'spec.gcp.{block}.{field} {raw[field]} contradicts deletionPolicy {dp} '
                             f'(Retain turns protection on, Delete/Force off)')
    final_backup = _final_backup(s.get('finalBackupConfig'))
    if dp == 'Delete' and final_backup is None:
        final_backup = {'enabled': True, 'retentionDays': 7}  # registry: Delete keeps a final backup (module: off)
    elif dp == 'Force':
        if final_backup and final_backup['enabled']:
            raise ValueError(f'spec.gcp.{block}.finalBackupConfig.enabled contradicts deletionPolicy Force (no final backup)')
        final_backup = None
    if not s.get('databaseVersion'):
        raise ValueError(f'spec.engineVersion (or gcp.{block}.databaseVersion) is required on GCP, e.g. "16" or "8.0"')
    if s.get('passwordValidationPolicyConfig') and not mysql:
        complexity = s['passwordValidationPolicyConfig'].get('complexity')
    else:
        complexity = None
    special = s['enableRandomPasswordSpecial'] or complexity == 'COMPLEXITY_DEFAULT'

    network = _network(c)
    if network is None:
        return  # base keeps live resources and reports the dependency
    creds = Credentials(c)
    live = any(n not in ('credentials',) and n != c.CONNECTION_RESOURCE for n, _ in c.request.observed.resources)

    users = {}
    if s['enableDefaultUser']:
        users['default'] = (s['userName'], 'password')
    for u in s.get('additionalUsers') or []:
        if u.get('randomPassword') is False:
            raise ValueError(f'spec.gcp.{block}.additionalUsers[{u["name"]}].randomPassword: passwords never go in the '
                             'spec; the registry generates them into the credentials Secret (leave it unset)')
        users[f'user-{u["name"]}'] = (u['name'], f'user-{u["name"]}')
    for _, key in users.values():
        creds.want(key, special)
    if users and not creds.ready and not live:
        creds.compose()
        c.status.message = 'Creating the credentials Secret'
        c.ready = False
        return

    def mr(key, kind, for_provider, external=None, api=SQL):
        r = c.resources[key](kind, api)
        r.spec.forProvider = _clean({'project': project, **for_provider})
        if external:
            r.metadata.annotations['crossplane.io/external-name'] = external
        return r

    labels = {**c.tags, **(s.get('userLabels') or {})}
    backup = dict(s.get('backupConfiguration') or {})
    regional = s['availabilityType'] == 'REGIONAL'
    retained, unit = backup.pop('retainedBackups', None), backup.pop('retentionUnit', None)
    if mysql:
        backup_cfg = {**backup, 'binaryLogEnabled': True if regional else backup.get('binaryLogEnabled'),
                      'enabled': True if regional else backup.get('enabled', False) and not s.get('masterInstanceName'),
                      'pointInTimeRecoveryEnabled': backup.get('pointInTimeRecoveryEnabled', False)}
    else:
        backup_cfg = {**backup, 'enabled': backup.get('enabled', regional),
                      'pointInTimeRecoveryEnabled': backup.get('pointInTimeRecoveryEnabled', regional)}
    if retained is not None or unit is not None:
        backup_cfg['backupRetentionSettings'] = {'retainedBackups': retained, 'retentionUnit': unit}
    secondary = s.get('masterInstanceName') is not None
    pvp = s.get('passwordValidationPolicyConfig')
    if pvp and not mysql:
        pvp = {'enablePasswordPolicy': True, 'minLength': pvp.get('minLength', 8),
               'complexity': pvp.get('complexity', 'COMPLEXITY_DEFAULT'), 'reuseInterval': pvp.get('reuseInterval'),
               'disallowUsernameSubstring': pvp.get('disallowUsernameSubstring', True),
               'passwordChangeInterval': pvp.get('passwordChangeInterval')}
    elif pvp:
        pvp = {'enablePasswordPolicy': True, **{k: v for k, v in pvp.items() if k != 'passwordChangeInterval'}}

    settings = {
        'tier': s['tier'], 'edition': s.get('edition'), 'activationPolicy': s['activationPolicy'],
        'availabilityType': s['availabilityType'], 'deletionProtectionEnabled': retain,
        'connectorEnforcement': 'REQUIRED' if s['connectorEnforcement'] else 'NOT_REQUIRED',
        'enableGoogleMlIntegration': s['enableGoogleMlIntegration'], 'enableDataplexIntegration': s['enableDataplexIntegration'],
        'retainBackupsOnDelete': s['retainBackupsOnDelete'], 'autoUpgradeEnabled': s.get('autoUpgradeEnabled') if mysql else None,
        'backupConfiguration': None if secondary and not mysql else backup_cfg,
        'dataCacheConfig': {'dataCacheEnabled': s['dataCacheEnabled']} if s.get('edition') == 'ENTERPRISE_PLUS' else None,
        'denyMaintenancePeriod': None if secondary and not mysql else (s.get('denyMaintenancePeriod') or [None])[0],
        'ipConfiguration': _ip(s.get('ipConfiguration'), network),
        'insightsConfig': _insights(s.get('insightsConfig')), 'finalBackupConfig': final_backup,
        'passwordValidationPolicy': None if secondary and not mysql else pvp,
        'diskAutoresize': s['diskAutoresize'], 'diskAutoresizeLimit': s['diskAutoresizeLimit'], 'diskSize': s['diskSize'],
        'diskType': s['diskType'], 'dataDiskProvisionedIops': s.get('dataDiskProvisionedIops'),
        'dataDiskProvisionedThroughput': s.get('dataDiskProvisionedThroughput'), 'pricingPlan': s['pricingPlan'],
        'connectionPoolConfig': _pool(s.get('connectionPoolConfig')), 'databaseFlags': s.get('databaseFlags'),
        'userLabels': labels,
        'locationPreference': {'zone': s['zone'], 'secondaryZone': None if secondary else s.get('secondaryZone'),
                               'followGaeApplication': None if secondary else s.get('followGaeApplication')}
        if s.get('zone') else None,
        'maintenanceWindow': None if secondary and not mysql else {
            'day': s['maintenanceWindowDay'], 'hour': s['maintenanceWindowHour'],
            'updateTrack': s['maintenanceWindowUpdateTrack']}}
    inst = mr('instance', 'DatabaseInstance', {
        'region': region, 'databaseVersion': s['databaseVersion'], 'maintenanceVersion': s.get('maintenanceVersion'),
        'encryptionKeyName': s.get('encryptionKeyName'), 'deletionProtection': retain,
        'masterInstanceName': s.get('masterInstanceName'),
        'instanceType': ('READ_REPLICA_INSTANCE' if secondary else s.get('instanceType')) if not mysql else s.get('instanceType'),
        'replicationCluster': {'failoverDrReplicaName': s['failoverDrReplicaName']} if s.get('failoverDrReplicaName') else None,
        'settings': settings}, external=name)
    obs = plain(inst.observed.status.atProvider) or {}
    instance_id = inst.status.atProvider.id  # databases/users wait for the instance

    def child(key, kind, fp, external):
        r = mr(key, kind, fp, external=external)
        r.spec.forProvider.instance = instance_id
        return r

    if s['enableDefaultDb']:
        child('database', 'Database', {'charset': s['dbCharset'] or None, 'collation': s['dbCollation'] or None,
                                       'deletionPolicy': s.get('databaseDeletionPolicy')}, s['dbName'])
    for d in s.get('additionalDatabases') or []:
        child(f'database-{d["name"]}', 'Database', {'charset': d.get('charset'), 'collation': d.get('collation'),
                                                    'deletionPolicy': s.get('databaseDeletionPolicy')}, d['name'])
    host_of = {u['name']: u for u in s.get('additionalUsers') or []}
    for rkey, (uname, ckey) in users.items():
        u = host_of.get(uname) if rkey != 'default' else None
        child(f'user-{uname}' if rkey != 'default' else 'user', 'User', {
            'host': ((u or {}).get('host') or s['userHost']) if mysql else None,
            'type': (u or {}).get('type') if mysql else None,
            'passwordSecretRef': creds.ref(ckey), 'deletionPolicy': s.get('userDeletionPolicy')}, uname)
    for iu in s.get('iamUsers') or []:
        email = iu['email']
        sa = email.endswith('gserviceaccount.com')
        uname = email if mysql else email.removesuffix('.gserviceaccount.com')
        utype = 'CLOUD_IAM_SERVICE_ACCOUNT' if sa else (iu.get('type') or 'CLOUD_IAM_USER')
        child(f'iam-user-{iu["id"]}', 'User', {'type': utype, 'databaseRoles': iu.get('databaseRoles'),
                                               'deletionPolicy': s.get('userDeletionPolicy')}, uname)
    sa_email = obs.get('serviceAccountEmailAddress') or (c.observed_status.get('gcp') or {}).get('instanceServiceAccountEmailAddress')
    for role in s.get('databaseIntegrationRoles') or []:
        if sa_email:
            mr(f'iam-{role.split("/")[-1].replace(".", "-").lower()}', 'ProjectIAMMember',
               {'role': role, 'member': f'serviceAccount:{sa_email}'}, api=CLOUDPLATFORM)

    replicas = {}
    zone = s.get('zone')
    for rr in s.get('readReplicas') or []:
        rname = rr.get('nameOverride') or f'{name}-replica{s["readReplicaNameSuffix"]}{rr["name"]}'
        rzone = rr.get('zone') or zone
        if not rzone:
            raise ValueError(f'spec.gcp.{block}.readReplicas[{rr["name"]}].zone (or gcp.{block}.zone) is required')
        rregion = '-'.join(rzone.split('-')[:2])
        hyper = rr.get('diskType') in (None, 'HYPERDISK_BALANCED')
        edition = rr.get('edition') or s.get('edition')
        rbackup = rr.get('backupConfiguration') if mysql else None
        r = mr(f'replica-{rr["name"]}', 'DatabaseInstance', {
            'region': rregion,
            'databaseVersion': (s.get('replicaDatabaseVersion') or s['databaseVersion']) if mysql else s['databaseVersion'],
            'deletionProtection': s['readReplicaDeletionProtection'],
            'encryptionKeyName': None if rregion == region else rr.get('encryptionKeyName'),
            'replicaConfiguration': {'failoverTarget': False} if mysql else None,
            'settings': {
                'tier': rr.get('tier') or s['tier'], 'edition': edition, 'activationPolicy': 'ALWAYS',
                'availabilityType': rr.get('availabilityType') or s['availabilityType'],
                'deletionProtectionEnabled': s['readReplicaDeletionProtectionEnabled'],
                'backupConfiguration': rbackup and {**rbackup, **({'backupRetentionSettings': {
                    'retainedBackups': retained, 'retentionUnit': unit}} if retained is not None or unit is not None else {})},
                'ipConfiguration': _ip(rr.get('ipConfiguration'), network, replica=True) or {
                    'enablePrivatePathForGoogleCloudServices': False},
                'insightsConfig': _insights(rr.get('insightsConfig') or s.get('insightsConfig')),
                'finalBackupConfig': _final_backup(rr.get('finalBackupConfig')),
                'diskAutoresize': rr.get('diskAutoresize', s['diskAutoresize']),
                'diskAutoresizeLimit': rr.get('diskAutoresizeLimit', s['diskAutoresizeLimit']),
                'diskSize': rr.get('diskSize') or s['diskSize'], 'diskType': rr.get('diskType') or s['diskType'],
                'dataDiskProvisionedIops': rr.get('dataDiskProvisionedIops') or (s.get('dataDiskProvisionedIops') if hyper else None),
                'dataDiskProvisionedThroughput': rr.get('dataDiskProvisionedThroughput') or
                (s.get('dataDiskProvisionedThroughput') if hyper else None),
                'pricingPlan': 'PER_USE', 'userLabels': {**c.tags, **(rr.get('userLabels') or s.get('userLabels') or {})},
                'connectionPoolConfig': _pool(rr.get('connectionPoolConfig')), 'databaseFlags': rr.get('databaseFlags'),
                'locationPreference': {'zone': rzone},
                'dataCacheConfig': {'dataCacheEnabled': True}
                if (edition or 'ENTERPRISE') == 'ENTERPRISE_PLUS' and (rr.get('dataCacheEnabled') or s['dataCacheEnabled']) else None,
            }}, external=rname)
        r.spec.forProvider.masterInstanceName = instance_id
        replicas[rr['name']] = plain(r.observed.status.atProvider) or {}

    last = c.observed_status.get('gcp') or {}
    private = bool((settings['ipConfiguration'] or {}).get('privateNetwork'))
    host = (obs.get('privateIpAddress') if private else obs.get('publicIpAddress') or obs.get('firstIpAddress')) \
        or last.get('instanceHost')
    reader = next((r.get('privateIpAddress') if private else r.get('publicIpAddress') or r.get('firstIpAddress')
                   for r in replicas.values() if r), None) or last.get('replicaHost')
    conn = obs.get('connectionName') or last.get('instanceConnectionName')
    if host:
        c.status.endpoint = {'address': host, 'port': port}
    if reader:
        c.status.readerEndpoint = {'address': reader, 'port': port}
    outputs = {
        'instanceName': name if obs else None, 'instanceConnectionName': conn, 'instanceHost': host,
        'instanceSelfLink': obs.get('selfLink'), 'instanceFirstIpAddress': obs.get('firstIpAddress'),
        'privateIpAddress': obs.get('privateIpAddress'), 'publicIpAddress': obs.get('publicIpAddress'),
        'instanceServiceAccountEmailAddress': sa_email, 'replicaHost': reader,
        'replicas': {k: {'connectionName': v.get('connectionName'), 'selfLink': v.get('selfLink'),
                         'firstIpAddress': v.get('firstIpAddress')} for k, v in replicas.items() if v} or None}
    for k, v in outputs.items():
        if v not in (None, '', [], {}):
            c.status.gcp[k] = v

    user = s['userName'] if s['enableDefaultUser'] else None
    password = creds.values.get('password') if s['enableDefaultUser'] else None
    db = s['dbName'] if s['enableDefaultDb'] else ((s.get('additionalDatabases') or [{}])[0].get('name'))
    values = {'DATABASE_HOST': host, 'DATABASE_PORT': port, 'DATABASE_NAME': db, 'DATABASE_USER': user,
              'DATABASE_PASSWORD': password, 'DATABASE_ENGINE': engine, 'DATABASE_READER_HOST': reader,
              'DATABASE_CONNECTION_NAME': conn}
    if host and user and password:
        values['DATABASE_URL'] = _url(engine, user, password, host, port, db)
    c.publish_connection(values, required=('DATABASE_HOST',))
    creds.compose()
