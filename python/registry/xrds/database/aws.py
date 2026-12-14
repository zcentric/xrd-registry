"""AWS rendering for Database: spec.aws.instance mirrors terraform-aws-modules/rds/aws 7.2.2 (root + submodules),
spec.aws.aurora mirrors terraform-aws-modules/rds-aurora/aws 10.4.2, resource by resource.

c.cloud_spec already has Guardrail defaults/locks and the root fields applied. managementPolicies and
providerConfigRef are applied by RegistryComposite afterwards. Design: docs/superpowers/specs/2026-12-12-database-design.md.
"""
import hashlib
from urllib.parse import quote

from registry.core.base import plain
from registry.core.tags import org_tags

from . import upgrade
from .credentials import Credentials

RDS = 'rds.aws.m.upbound.io/v1beta1'
EC2 = 'ec2.aws.m.upbound.io/v1beta1'
LOGS = 'cloudwatchlogs.aws.m.upbound.io/v1beta1'
SCALING = 'appautoscaling.aws.m.upbound.io/v1beta1'
SECRETS = 'secretsmanager.aws.m.upbound.io/v1beta1'

# Module variable defaults (camelCased; hack/tfschema.py … defaults). Never in the schema.
# manageMasterUserPassword: the modules default to true; the registry defaults to false so the generated password
# reaches the app's Secret (design decision). Set it true for the RDS-managed Secrets Manager secret.
INSTANCE_DEFAULTS = {
    'allowMajorVersionUpgrade': False, 'applyImmediately': False, 'autoMinorVersionUpgrade': True,
    'cloudwatchLogGroupRetentionInDays': 7, 'copyTagsToSnapshot': True, 'createCloudwatchLogGroup': False,
    'createDbOptionGroup': True, 'createDbParameterGroup': True, 'createDbSubnetGroup': False, 'dedicatedLogVolume': False,
    'deleteAutomatedBackups': True, 'deletionProtection': False, 'finalSnapshotIdentifierPrefix': 'final',
    'iamDatabaseAuthenticationEnabled': False, 'manageMasterUserPassword': False, 'manageMasterUserPasswordRotation': False,
    'maxAllocatedStorage': 0, 'monitoringInterval': 0, 'multiAz': False, 'performanceInsightsEnabled': False,
    'performanceInsightsRetentionPeriod': 7, 'publiclyAccessible': False, 'skipFinalSnapshot': False, 'storageEncrypted': True}
AURORA_DEFAULTS = {
    'allowMajorVersionUpgrade': False, 'autoscalingEnabled': False, 'autoscalingMaxCapacity': 2, 'autoscalingMinCapacity': 0,
    'autoscalingPolicyName': 'target-metric', 'autoscalingScaleInCooldown': 300, 'autoscalingScaleOutCooldown': 300,
    'autoscalingTargetConnections': 700, 'autoscalingTargetCpu': 70, 'cloudwatchLogGroupRetentionInDays': 7,
    'clusterMonitoringInterval': 0, 'copyTagsToSnapshot': True, 'createCloudwatchLogGroup': False, 'createDbSubnetGroup': False,
    'createSecurityGroup': True, 'dbSubnetGroupName': '', 'engineMode': 'provisioned', 'isPrimaryCluster': True,
    'manageMasterUserPassword': False, 'manageMasterUserPasswordRotation': False, 'monitoringRoleArn': '',
    'predefinedMetricType': 'RDSReaderAverageCPUUtilization', 'securityGroupName': '', 'skipFinalSnapshot': False,
    'storageEncrypted': True, 'vpcId': ''}

INSTANCE_FIELDS = (  # module inputs passed to aws_db_instance unchanged
    'engineVersion', 'engineLifecycleSupport', 'instanceClass', 'allocatedStorage', 'storageType', 'storageEncrypted',
    'kmsKeyId', 'licenseModel', 'dbName', 'port', 'domain', 'domainAuthSecretArn', 'domainDnsIps', 'domainFqdn',
    'domainIamRoleName', 'domainOu', 'iamDatabaseAuthenticationEnabled', 'customIamInstanceProfile', 'vpcSecurityGroupIds',
    'customerOwnedIpEnabled', 'networkType', 'availabilityZone', 'multiAz', 'iops', 'storageThroughput',
    'publiclyAccessible', 'caCertIdentifier', 'dedicatedLogVolume', 'upgradeStorageConfig', 'allowMajorVersionUpgrade',
    'autoMinorVersionUpgrade', 'applyImmediately', 'maintenanceWindow', 'snapshotIdentifier', 'copyTagsToSnapshot',
    'performanceInsightsEnabled', 'replicateSourceDb', 'replicaMode', 'backupWindow', 'maxAllocatedStorage',
    'monitoringInterval', 'databaseInsightsMode', 'characterSetName', 'ncharCharacterSetName', 'timezone',
    'enabledCloudwatchLogsExports', 'deleteAutomatedBackups', 'restoreToPointInTime', 'blueGreenUpdate')
CLUSTER_FIELDS = (
    'allocatedStorage', 'allowMajorVersionUpgrade', 'applyImmediately', 'autoMinorVersionUpgrade', 'availabilityZones',
    'backupRetentionPeriod', 'clusterMembers', 'clusterScalabilityType', 'copyTagsToSnapshot', 'databaseInsightsMode',
    'deleteAutomatedBackups', 'enableGlobalWriteForwarding', 'enableLocalWriteForwarding', 'enabledCloudwatchLogsExports',
    'enableHttpEndpoint', 'engineVersion', 'engineLifecycleSupport', 'globalClusterIdentifier', 'domain',
    'domainIamRoleName', 'iamDatabaseAuthenticationEnabled', 'iops', 'kmsKeyId', 'networkType',
    'preferredMaintenanceWindow', 'replicationSourceIdentifier', 'restoreToPointInTime', 'snapshotIdentifier',
    'sourceRegion', 'storageEncrypted', 'storageType')


def _clean(d):
    """Drop None and empty dicts recursively (TF null / absent block)."""
    if isinstance(d, dict):
        out = {k: _clean(v) for k, v in d.items() if v is not None}
        return {k: v for k, v in out.items() if v != {}}
    if isinstance(d, list):
        return [_clean(v) for v in d]
    return d


def _external(r, name):
    r.metadata.annotations['crossplane.io/external-name'] = name


def _major(engine: str, version: str | None) -> str | None:
    """Parameter-group family part / option-group major version: postgres 16, mysql 8.0, mariadb 10.11."""
    if not version:
        return None
    parts = str(version).split('.')
    return parts[0] if engine in ('postgres', 'aurora-postgresql') else '.'.join(parts[:2]) if len(parts) > 1 else None


def family(engine: str, version: str | None) -> str | None:
    """postgres16, mysql8.0, mariadb10.11, aurora-postgresql16, aurora-mysql8.0; None when the version is unknown."""
    major = _major(engine, version)
    return f'{engine}{major}' if major else None


def _url(engine, user, password, host, port, db):
    scheme = 'postgresql' if 'postgres' in engine else 'mysql'
    return f'{scheme}://{quote(user, safe="")}:{quote(password, safe="")}@{host}:{port}/{quote(db or "", safe="")}'


def _deletion(c, raw: dict, field_skip: str = 'skipFinalSnapshot') -> tuple[bool, bool]:
    """(deletionProtection, skipFinalSnapshot) from deletionPolicy; an explicit contradicting value is rejected."""
    dp = c.deletion_policy
    protect, skip = dp == 'Retain', dp == 'Force'
    block = c.block
    if raw.get('deletionProtection') is not None and raw['deletionProtection'] != protect:
        raise ValueError(f'spec.aws.{block}.deletionProtection {raw["deletionProtection"]} contradicts deletionPolicy {dp} '
                         f'(Retain turns protection on, Delete/Force off)')
    if dp != 'Retain' and raw.get(field_skip) is not None and raw[field_skip] != skip:
        raise ValueError(f'spec.aws.{block}.{field_skip} {raw[field_skip]} contradicts deletionPolicy {dp} '
                         f'(Delete takes a final snapshot, Force skips it)')
    return protect, raw.get(field_skip, skip) if dp == 'Retain' else skip


def _network(c, s, subnets_field):
    """{'vpcId', 'subnets', 'subnetGroup'} from spec.networkRef; {} without one. None = waiting for the lookup."""
    ref = c.effective.get('networkRef')
    if not ref:
        return {}
    st = c.require('NetworkLookup', ref['name'])
    if st is None:
        return None
    net = st.get('aws') or {}
    tier = ref.get('subnets')
    group = net.get('databaseSubnetGroupName') if not tier else None
    subnets = net.get(f'{tier or "database"}Subnets') or ([] if tier else net.get('privateSubnets')) or []
    if not group and not subnets and not s.get(subnets_field):
        raise ValueError(f'spec.networkRef: NetworkLookup {ref["name"]} has no {tier or "database or private"} subnets')
    return {'vpcId': net.get('vpcId'), 'subnets': subnets, 'subnetGroup': group}


def _snapshot_id(c, prefix, name, snapshot):
    """The module's "<prefix>-<identifier>-<random hex>": the hex is stable per XR (random_id keepers)."""
    h = hashlib.sha256(f'{c.xr_namespace}/{c.xr_name}/{name}/{snapshot or ""}'.encode()).hexdigest()[:8]
    return f'{prefix}-{name}-{h}'


def compose(c):
    c.block = 'aurora' if c.effective.get('aurora') else 'instance'
    region = c.cloud_spec['region']
    raw = {k: v for k, v in (c.cloud_spec.get(c.block) or {}).items() if v is not None}
    defaults = AURORA_DEFAULTS if c.block == 'aurora' else INSTANCE_DEFAULTS
    s = {**defaults, **raw}
    name = c.effective['name']
    creds = Credentials(c)
    live = any(n not in ('credentials', 'connection-secret') for n, _ in c.request.observed.resources)

    def mr(key, kind, api, for_provider, tags=None, external=None):
        r = c.resources[key](kind, api)
        fp = {'region': region, **for_provider}
        if tags is not None:
            fp['tags'] = {**c.tags, **tags, **org_tags(c.xr_namespace, c.xr_name)}
        r.spec.forProvider = _clean(fp)
        if external:
            _external(r, external)
        return r

    network = _network(c, s, 'subnets' if c.block == 'aurora' else 'subnetIds')
    if network is None:
        return  # the base keeps live resources and reports the dependency
    manage = s['manageMasterUserPassword']
    replica = c.block == 'instance' and s.get('replicateSourceDb') is not None
    password = None
    if not manage and not replica and s.get('isPrimaryCluster', True):
        password = creds.want('password')
        if not creds.ready and not live:
            creds.compose()
            c.status.message = 'Creating the credentials Secret'
            c.ready = False
            return
    aurora = c.block == 'aurora'
    engine = s.get('engine') or ('aurora-postgresql' if aurora else None)
    plan = upgrade.Plan(c, s, aurora, 'cluster' if aurora else 'instance', lambda a, b: _major(engine, a) != _major(engine, b))
    s['engineVersion'] = plan.version  # held at the running version while an upgrade waits (upgrade.py)
    c.upgrade_targets, c.upgrade_ready = {}, True
    (_aurora if aurora else _instance)(c, s, raw, region, name, mr, network, creds, password, plan)
    rec = upgrade.act(c, plan, region, name, c.upgrade_targets, c.upgrade_ready)
    upgrade.keep_old(c, ('cluster-parameter-group', 'db-parameter-group') if aurora else ('parameter-group', 'option-group'),
                     plan.pending, rec)
    creds.compose()


def _log_groups(c, s, mr, kind, name):
    if not s['createCloudwatchLogGroup']:
        return
    for log in s.get('enabledCloudwatchLogsExports') or []:
        mr(f'log-group-{log}', 'Group', LOGS, {
            'retentionInDays': s['cloudwatchLogGroupRetentionInDays'], 'kmsKeyId': s.get('cloudwatchLogGroupKmsKeyId'),
            'skipDestroy': s.get('cloudwatchLogGroupSkipDestroy'), 'logGroupClass': s.get('cloudwatchLogGroupClass')},
           tags=s.get('cloudwatchLogGroupTags') or {}, external=f'/aws/rds/{kind}/{name}/{log}')


def _rotation(s, mr, secret_arn):
    if s['manageMasterUserPassword'] and s['manageMasterUserPasswordRotation'] and secret_arn:
        mr('secret-rotation', 'SecretRotation', SECRETS, {
            'secretId': secret_arn, 'rotateImmediately': s.get('masterUserPasswordRotateImmediately'),
            'rotationRules': {'automaticallyAfterDays': s.get('masterUserPasswordRotationAutomaticallyAfterDays'),
                              'duration': s.get('masterUserPasswordRotationDuration'),
                              'scheduleExpression': s.get('masterUserPasswordRotationScheduleExpression')}})


def _publish(c, engine, s, host, port, db, user, password, reader, secret_arn, region, outputs):
    for k, v in outputs.items():
        if v not in (None, '', [], {}):
            c.status.aws[k] = v
    port = int(port) if port is not None else None  # observed numbers arrive as floats
    if host:
        c.status.endpoint = {'address': host, 'port': port}
    if reader:
        c.status.readerEndpoint = {'address': reader, 'port': port}
    values = {'DATABASE_HOST': host, 'DATABASE_PORT': port, 'DATABASE_NAME': db, 'DATABASE_USER': user,
              'DATABASE_PASSWORD': password, 'DATABASE_ENGINE': engine, 'DATABASE_READER_HOST': reader,
              'DATABASE_PASSWORD_SECRET_ARN': secret_arn, 'DATABASE_REGION': region}
    if host and password and user:
        values['DATABASE_URL'] = _url(engine, user, password, host, port, db)
    c.publish_connection(values, required=('DATABASE_HOST', 'DATABASE_PASSWORD_SECRET_ARN' if secret_arn else 'DATABASE_PASSWORD'))


# --- RDS instance (terraform-aws-modules/rds/aws) ---------------------------------------------------------------

def _instance(c, s, raw, region, name, mr, network, creds, password, plan):
    engine = s.get('engine')
    replica = s.get('replicateSourceDb') is not None
    if not s.get('instanceClass'):
        raise ValueError('spec.aws.instance.instanceClass is required (e.g. db.t4g.micro)')
    if not replica and not s.get('snapshotIdentifier') and not s.get('username'):
        raise ValueError('spec.username (or aws.instance.username) is required')
    if not replica and not s.get('snapshotIdentifier') and not s.get('allocatedStorage'):
        raise ValueError('spec.storageGb (or aws.instance.allocatedStorage) is required for an RDS instance')
    protect, skip = _deletion(c, raw)

    # subnet group: explicit fields win, else the NetworkLookup's database subnet group or its subnets
    subnet_group = s.get('dbSubnetGroupName')
    create_sn = s['createDbSubnetGroup']
    subnet_ids = s.get('subnetIds')
    if network and not subnet_group and 'createDbSubnetGroup' not in raw and not subnet_ids:
        if network['subnetGroup']:
            subnet_group = network['subnetGroup']
        else:
            create_sn, subnet_ids = True, network['subnets']
    if create_sn:
        subnet_group = s.get('dbSubnetGroupName') or name
        mr('subnet-group', 'SubnetGroup', RDS, {
            'description': s.get('dbSubnetGroupDescription') or f'{subnet_group} subnet group', 'subnetIds': subnet_ids or []},
           tags={**(s.get('dbSubnetGroupTags') or {}), 'Name': subnet_group}, external=subnet_group)

    # parameter group (needs a family: given, or derived from engine + engineVersion)
    parameter_group = s.get('parameterGroupName')
    # a held upgrade keeps the running version's family; the consumer's family names the target's
    fam = family(engine, s.get('engineVersion')) if plan.held else s.get('family') or family(engine, s.get('engineVersion'))
    if s['createDbParameterGroup'] and fam:
        pg_key, parameter_group = upgrade.versioned(c, 'parameter-group', s.get('parameterGroupName') or name, 'family', fam)
        mr(pg_key, 'ParameterGroup', RDS, {
            'description': s.get('parameterGroupDescription') or f'{parameter_group} parameter group', 'family': fam,
            'parameter': s.get('parameters'), 'skipDestroy': s.get('parameterGroupSkipDestroy')},
           tags={**(s.get('dbParameterGroupTags') or {}), 'Name': parameter_group}, external=parameter_group)

    # option group (not for postgres; needs the major engine version)
    option_group = s.get('optionGroupName')
    major = _major(engine, s.get('engineVersion')) if plan.held else \
        s.get('majorEngineVersion') or _major(engine, s.get('engineVersion'))
    if s['createDbOptionGroup'] and engine != 'postgres' and major:
        og_key, option_group = upgrade.versioned(c, 'option-group', s.get('optionGroupName') or name, 'majorEngineVersion', major)
        mr(og_key, 'OptionGroup', RDS, {
            'optionGroupDescription': s.get('optionGroupDescription') or f'{option_group} option group',
            'engineName': engine, 'majorEngineVersion': major, 'option': s.get('options'),
            'skipDestroy': s.get('optionGroupSkipDestroy')},
           tags={**(s.get('dbOptionGroupTags') or {}), 'Name': option_group}, external=option_group)

    _log_groups(c, s, mr, 'instance', name)

    fp = {f: s.get(f) for f in INSTANCE_FIELDS}
    pi = s['performanceInsightsEnabled']
    fp.update({
        'engine': None if replica else engine, 'username': None if replica else s.get('username'),
        'manageMasterUserPassword': True if s['manageMasterUserPassword'] and not replica else None,
        'masterUserSecretKmsKeyId': s.get('masterUserSecretKmsKeyId') if s['manageMasterUserPassword'] and not replica else None,
        'dbSubnetGroupName': subnet_group, 'parameterGroupName': parameter_group,
        'optionGroupName': option_group if engine != 'postgres' else None,
        'performanceInsightsRetentionPeriod': s.get('performanceInsightsRetentionPeriod') if pi else None,
        'performanceInsightsKmsKeyId': s.get('performanceInsightsKmsKeyId') if pi else None,
        'backupRetentionPeriod': (s.get('backupRetentionPeriod') if s.get('backupRetentionPeriod') is not None else 1)
        if s.get('blueGreenUpdate') else s.get('backupRetentionPeriod'),
        'monitoringRoleArn': s.get('monitoringRoleArn') if s['monitoringInterval'] > 0 else None,
        'deletionProtection': protect, 'skipFinalSnapshot': skip,
        'finalSnapshotIdentifier': None if skip else _snapshot_id(c, s['finalSnapshotIdentifierPrefix'], name, s.get('snapshotIdentifier')),
        's3Import': {**s['s3Import'], 'sourceEngine': 'mysql'} if s.get('s3Import') else None})
    if password is not None:
        fp['passwordSecretRef'] = creds.ref('password')
    fp['identifier'] = name  # Instance's external name is the provider's id, not the identifier
    inst = mr('instance', 'Instance', RDS, fp, tags=s.get('dbInstanceTags') or {})

    obs = plain(inst.observed.status.atProvider) or {}
    last = c.observed_status.get('aws') or {}
    for feature, role in (s.get('dbInstanceRoleAssociations') or {}).items():
        mr(f'role-{feature.lower()}', 'InstanceRoleAssociation', RDS,
           {'dbInstanceIdentifier': name, 'featureName': feature, 'roleArn': role})
    secret_arn = ((obs.get('masterUserSecret') or [{}])[0] or {}).get('secretArn') or last.get('dbInstanceMasterUserSecretArn')
    _rotation(s, mr, secret_arn)

    host = obs.get('address') or last.get('dbInstanceAddress')
    port = obs.get('port') or last.get('dbInstancePort') or s.get('port')
    _publish(c, engine, s, host, port, s.get('dbName'), s.get('username'), password, None, secret_arn, region, {
        'dbInstanceAddress': host, 'dbInstanceArn': obs.get('arn'), 'dbInstanceAvailabilityZone': obs.get('availabilityZone'),
        'dbInstanceEndpoint': obs.get('endpoint'), 'dbInstanceEngine': obs.get('engine'),
        'dbInstanceEngineVersionActual': obs.get('engineVersionActual'), 'dbInstanceHostedZoneId': obs.get('hostedZoneId'),
        'dbInstanceIdentifier': name if obs else None, 'dbInstanceResourceId': obs.get('resourceId'),
        'dbInstanceStatus': obs.get('status'), 'dbInstanceName': obs.get('dbName'), 'dbInstanceUsername': obs.get('username'),
        'dbInstancePort': port if obs else None, 'dbInstanceCaCertIdentifier': obs.get('caCertIdentifier'),
        'dbInstanceMasterUserSecretArn': secret_arn, 'dbSubnetGroupId': subnet_group if create_sn else None,
        'dbParameterGroupId': parameter_group, 'dbOptionGroupId': option_group})


# --- Aurora cluster (terraform-aws-modules/rds-aurora/aws) ------------------------------------------------------

def _aurora(c, s, raw, region, name, mr, network, creds, password, plan):
    engine = s.get('engine') or 'aurora-postgresql'
    port = s.get('port') or (5432 if 'postgres' in engine else 3306)
    serverless = s['engineMode'] == 'serverless'
    protect, skip = _deletion(c, raw)
    if s['isPrimaryCluster'] and not s.get('snapshotIdentifier') and not s.get('globalClusterIdentifier') \
            and not s.get('masterUsername'):
        raise ValueError('spec.username (or aws.aurora.masterUsername) is required')

    # subnet group: the module names it dbSubnetGroupName or the cluster name, created when asked
    subnet_group = s.get('dbSubnetGroupName') or name
    create_sn, subnets = s['createDbSubnetGroup'], s.get('subnets')
    if network and not raw.get('dbSubnetGroupName') and 'createDbSubnetGroup' not in raw and not subnets:
        if network['subnetGroup']:
            subnet_group = network['subnetGroup']
        else:
            create_sn, subnets = True, network['subnets']
    if create_sn:
        mr('subnet-group', 'SubnetGroup', RDS, {'description': f'For Aurora cluster {name}', 'subnetIds': subnets or []},
           tags={}, external=subnet_group)

    # security group + rules
    sg_ids = list(s.get('vpcSecurityGroupIds') or [])
    sg = None
    if s['createSecurityGroup']:
        vpc_id = s.get('vpcId') or (network or {}).get('vpcId')
        if not vpc_id:
            raise ValueError('spec.aws.aurora: set networkRef or aurora.vpcId for its security group '
                             '(or aurora.createSecurityGroup: false)')
        sg_name = s.get('securityGroupName') or name
        sg = mr('security-group', 'SecurityGroup', EC2, {
            'name': sg_name, 'vpcId': vpc_id,
            'description': s.get('securityGroupDescription') or f'Control traffic to/from RDS Aurora {sg_name}'},
            tags={**(s.get('securityGroupTags') or {}), 'Name': sg_name})
        sg_id = sg.status.atProvider.id
        for egress, field in ((False, 'securityGroupIngressRules'), (True, 'securityGroupEgressRules')):
            for key, rule in (s.get(field) or {}).items():
                r = mr(f'sg-{"egress" if egress else "ingress"}-{key}',
                       'SecurityGroupEgressRule' if egress else 'SecurityGroupIngressRule', EC2, {
                           'cidrIpv4': rule.get('cidrIpv4'), 'cidrIpv6': rule.get('cidrIpv6'),
                           'description': rule.get('description'), 'ipProtocol': rule.get('ipProtocol') or 'tcp',
                           'prefixListId': rule.get('prefixListId'),
                           'fromPort': rule.get('fromPort') if rule.get('fromPort') is not None else (rule.get('toPort') or port if egress else port),
                           'toPort': rule.get('toPort') if rule.get('toPort') is not None else (port if egress else rule.get('fromPort') or port)},
                       tags={'Name': rule.get('name') or f'{sg_name}-{key}', **(rule.get('tags') or {})})
                r.spec.forProvider.securityGroupId = sg_id
                ref = rule.get('referencedSecurityGroupId')
                if ref == 'self':
                    r.spec.forProvider.referencedSecurityGroupId = sg_id
                elif ref:
                    r.spec.forProvider.referencedSecurityGroupId = ref

    def parameter_group(key, kind, pg):
        if not pg:
            return None
        k, pg_name = upgrade.versioned(c, key, pg.get('name') or name, 'family', pg['family'])
        r = mr(k, kind, RDS, {
            'family': pg['family'], 'description': pg.get('description') or f'{pg["family"]} for Aurora cluster {name}',
            'parameter': [{'name': p['name'], 'value': p['value'], 'applyMethod': p.get('applyMethod')}
                          for p in pg.get('parameters') or []]}, tags={}, external=pg_name)
        c.upgrade_ready = c.upgrade_ready and plain(r.observed.status.atProvider.id) is not None
        return pg_name

    # While an upgrade is held the cluster and its instances stay on the groups they use; the new family's groups are
    # created next to them (blue/green targets) and old ones stay until the upgrade is done (upgrade.keep_old).
    cluster_mr = upgrade.observed(c, 'cluster')
    in_use = ((cluster_mr.get('spec') or {}).get('forProvider') or {})
    cluster_pg_new = parameter_group('cluster-parameter-group', 'ClusterParameterGroup', s.get('clusterParameterGroup'))
    db_pg_new = parameter_group('db-parameter-group', 'ParameterGroup', s.get('dbParameterGroup'))
    c.upgrade_targets = {'cluster': cluster_pg_new, 'db': db_pg_new}
    cluster_pg = (in_use.get('dbClusterParameterGroupName') if plan.held else None) or cluster_pg_new \
        or s.get('clusterParameterGroupName')
    db_pg = db_pg_new
    if plan.held and db_pg_new:
        first = next((upgrade.observed(c, f'instance-{k}') for k in s.get('instances') or {}), {})
        db_pg = ((first.get('spec') or {}).get('forProvider') or {}).get('dbParameterGroupName') or db_pg_new
    _log_groups(c, s, mr, 'cluster', name)

    primary = s['isPrimaryCluster']
    fp = {f: s.get(f) for f in CLUSTER_FIELDS}
    fp.update({
        'engine': engine, 'engineMode': '' if s.get('clusterScalabilityType') == 'limitless' else s['engineMode'],
        'port': port, 'databaseName': s.get('databaseName') if primary else None,
        'masterUsername': s.get('masterUsername') if primary else None,
        'manageMasterUserPassword': True if s['manageMasterUserPassword'] and not s.get('globalClusterIdentifier') else None,
        'masterUserSecretKmsKeyId': s.get('masterUserSecretKmsKeyId') if s['manageMasterUserPassword'] else None,
        'backtrackWindow': s.get('backtrackWindow') if engine == 'aurora-mysql' and not serverless else None,
        'caCertificateIdentifier': s.get('clusterCaCertIdentifier'),
        'dbClusterInstanceClass': s.get('clusterInstanceClass') if s.get('allocatedStorage') is not None else None,
        'dbClusterParameterGroupName': cluster_pg,
        'dbInstanceParameterGroupName': s.get('clusterDbInstanceParameterGroupName') if s['allowMajorVersionUpgrade'] else None,
        'dbSubnetGroupName': subnet_group, 'deletionProtection': protect, 'skipFinalSnapshot': skip,
        'finalSnapshotIdentifier': None if skip else (s.get('finalSnapshotIdentifier') or _snapshot_id(c, 'final', name, s.get('snapshotIdentifier'))),
        'monitoringInterval': s['clusterMonitoringInterval'], 'monitoringRoleArn': s.get('monitoringRoleArn') or None,
        'performanceInsightsEnabled': s.get('clusterPerformanceInsightsEnabled'),
        'performanceInsightsKmsKeyId': s.get('clusterPerformanceInsightsKmsKeyId'),
        'performanceInsightsRetentionPeriod': s.get('clusterPerformanceInsightsRetentionPeriod'),
        'preferredBackupWindow': None if serverless else s.get('preferredBackupWindow'),
        's3Import': {**s['s3Import'], 'sourceEngine': 'mysql'} if s.get('s3Import') and not serverless else None,
        'scalingConfiguration': s.get('scalingConfiguration') if serverless else None,
        'serverlessv2ScalingConfiguration': s.get('serverlessv2ScalingConfiguration') if s['engineMode'] == 'provisioned' else None})
    if password is not None:
        fp['masterPasswordSecretRef'] = creds.ref('password')
    cluster = mr('cluster', 'Cluster', RDS, fp, tags=s.get('clusterTags') or {}, external=name)
    if sg is not None:
        cluster.spec.forProvider.vpcSecurityGroupIds = [sg.status.atProvider.id] + sg_ids  # waits for the group
    elif sg_ids:
        cluster.spec.forProvider.vpcSecurityGroupIds = sg_ids

    obs = plain(cluster.observed.status.atProvider) or {}
    last = c.observed_status.get('aws') or {}
    instances = {} if serverless else (s.get('instances') or {})
    members = {}
    for key, i in instances.items():
        ident = i.get('identifier') or f'{name}-{key}'
        cls = i.get('instanceClass') or s.get('clusterInstanceClass')
        if not cls:
            raise ValueError(f'spec.aws.aurora.instances.{key}: set instanceClass or aurora.clusterInstanceClass')
        pick = lambda f, cf=None: i.get(f) if i.get(f) is not None else s.get(cf or f)  # noqa: E731  coalesce(instance, cluster)
        r = mr(f'instance-{key}', 'ClusterInstance', RDS, {
            'clusterIdentifier': name, 'engine': engine, 'engineVersion': s.get('engineVersion'), 'instanceClass': cls,
            'applyImmediately': pick('applyImmediately'), 'autoMinorVersionUpgrade': pick('autoMinorVersionUpgrade'),
            'availabilityZone': i.get('availabilityZone'), 'caCertIdentifier': pick('caCertIdentifier', 'clusterCaCertIdentifier'),
            'copyTagsToSnapshot': pick('copyTagsToSnapshot'), 'customIamInstanceProfile': i.get('customIamInstanceProfile'),
            'dbParameterGroupName': db_pg or i.get('dbParameterGroupName'), 'dbSubnetGroupName': subnet_group,
            'monitoringInterval': pick('monitoringInterval', 'clusterMonitoringInterval'),
            'monitoringRoleArn': i.get('monitoringRoleArn'),
            'performanceInsightsEnabled': pick('performanceInsightsEnabled', 'clusterPerformanceInsightsEnabled'),
            'performanceInsightsKmsKeyId': pick('performanceInsightsKmsKeyId', 'clusterPerformanceInsightsKmsKeyId'),
            'performanceInsightsRetentionPeriod': pick('performanceInsightsRetentionPeriod', 'clusterPerformanceInsightsRetentionPeriod'),
            'preferredMaintenanceWindow': pick('preferredMaintenanceWindow'), 'promotionTier': i.get('promotionTier'),
            'publiclyAccessible': i.get('publiclyAccessible')}, tags=i.get('tags') or {}, external=ident)
        members[key] = plain(r.observed.status.atProvider) or {}

    for key, e in ({} if serverless else s.get('endpoints') or {}).items():
        mr(f'endpoint-{key}', 'ClusterEndpoint', RDS, {
            'clusterIdentifier': name, 'customEndpointType': e['type'], 'excludedMembers': e.get('excludedMembers'),
            'staticMembers': e.get('staticMembers')}, tags=e.get('tags') or {}, external=e['identifier'])
    for key, ra in (s.get('roleAssociations') or {}).items():
        mr(f'role-{key.lower()}', 'ClusterRoleAssociation', RDS,
           {'dbClusterIdentifier': name, 'featureName': ra.get('featureName') or key, 'roleArn': ra['roleArn']})

    arn = obs.get('arn') or last.get('clusterArn')
    stream = s.get('clusterActivityStream')
    if stream and arn:
        mr('activity-stream', 'ClusterActivityStream', RDS, {
            'engineNativeAuditFieldsIncluded': stream.get('includeAuditFields'), 'kmsKeyId': stream.get('kmsKeyId'),
            'mode': stream.get('mode'), 'resourceArn': arn})
    if s['autoscalingEnabled'] and not serverless:
        resource_id = f'cluster:{name}'
        mr('autoscaling-target', 'Target', SCALING, {
            'maxCapacity': s['autoscalingMaxCapacity'], 'minCapacity': s['autoscalingMinCapacity'],
            'resourceId': resource_id, 'scalableDimension': 'rds:cluster:ReadReplicaCount', 'serviceNamespace': 'rds'}, tags={})
        cpu = s['predefinedMetricType'] == 'RDSReaderAverageCPUUtilization'
        mr('autoscaling-policy', 'Policy', SCALING, {
            'policyType': 'TargetTrackingScaling', 'resourceId': resource_id,
            'scalableDimension': 'rds:cluster:ReadReplicaCount', 'serviceNamespace': 'rds',
            'targetTrackingScalingPolicyConfiguration': {
                'predefinedMetricSpecification': {'predefinedMetricType': s['predefinedMetricType']},
                'scaleInCooldown': s['autoscalingScaleInCooldown'], 'scaleOutCooldown': s['autoscalingScaleOutCooldown'],
                'targetValue': s['autoscalingTargetCpu'] if cpu else s['autoscalingTargetConnections']}},
           external=s['autoscalingPolicyName'])

    secret_arn = ((obs.get('masterUserSecret') or [{}])[0] or {}).get('secretArn') or last.get('clusterMasterUserSecretArn')
    _rotation(s, mr, secret_arn)
    host = obs.get('endpoint') or last.get('clusterEndpoint')
    reader = obs.get('readerEndpoint') or last.get('clusterReaderEndpoint')
    user = s.get('masterUsername')
    _publish(c, engine, s, host, port, s.get('databaseName'), user, password, reader, secret_arn, region, {
        'clusterArn': arn, 'clusterId': obs.get('id'), 'clusterResourceId': obs.get('clusterResourceId'),
        'clusterMembers': obs.get('clusterMembers'), 'clusterEndpoint': host, 'clusterReaderEndpoint': reader,
        'clusterEngineVersionActual': obs.get('engineVersionActual'), 'clusterDatabaseName': obs.get('databaseName'),
        'clusterPort': port if obs else None, 'clusterMasterUsername': obs.get('masterUsername'),
        'clusterMasterUserSecretArn': secret_arn, 'clusterHostedZoneId': obs.get('hostedZoneId'),
        'clusterInstances': {k: {'endpoint': v.get('endpoint'), 'writer': v.get('writer'), 'id': v.get('id')}
                             for k, v in members.items() if v} or None,
        'dbSubnetGroupName': subnet_group, 'securityGroupId': plain(sg.observed.status.atProvider.id) if sg is not None else None})

