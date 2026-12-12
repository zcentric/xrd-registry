"""AWS rendering for Cache. Mirrors terraform-aws-modules/elasticache/aws 1.11.2 main.tf (root module).

c.cloud_spec already has Guardrail defaults/locks applied. managementPolicies and
providerConfigRef are applied by RegistryComposite afterwards.
"""
from registry.core.base import plain
from registry.core.tags import org_tags

from . import common, maintenance

EC = 'elasticache.aws.m.upbound.io/v1beta1'
EC2 = 'ec2.aws.m.upbound.io/v1beta1'
LOGS = 'cloudwatchlogs.aws.m.upbound.io/v1beta1'

# Module variable defaults (camelCased). Never in the schema: Guardrails must see unset as unset.
MODULE_DEFAULTS = {
    'atRestEncryptionEnabled': True, 'clusterModeEnabled': False, 'createCluster': False,
    'createParameterGroup': False, 'createPrimaryGlobalReplicationGroup': False, 'createReplicationGroup': True,
    'createSecondaryGlobalReplicationGroup': False, 'createSecurityGroup': True, 'createSubnetGroup': True,
    'engine': 'redis', 'logDeliveryConfiguration': {'slow-log': {'destinationType': 'cloudwatch-logs', 'logFormat': 'json'}},
    'multiAzEnabled': False, 'numCacheNodes': 1, 'parameterGroupFamily': '', 'transitEncryptionEnabled': True,
}


def _clean(d):
    """Drop None values recursively (TF null = attribute not set)."""
    if isinstance(d, dict):
        return {k: _clean(v) for k, v in d.items() if v is not None}
    if isinstance(d, list):
        return [_clean(v) for v in d]
    return d


def _external(r, name):
    r.metadata.annotations['crossplane.io/external-name'] = name


def _network(c, s):
    """vpcId/subnetIds: explicit fields win, else from the referenced NetworkLookup. None = waiting."""
    ref = c.effective.get('networkRef')
    if not ref:
        return s.get('vpcId'), s.get('subnetIds') or []
    st = c.require('NetworkLookup', ref['name'])
    if st is None:
        return None
    net = st.get('aws') or {}
    tier = ref.get('subnets') or ('elasticache' if net.get('elasticacheSubnets') else 'private')
    subnets = s.get('subnetIds') or net.get(f'{tier}Subnets') or []
    if s['createSubnetGroup'] and not subnets:
        raise ValueError(f'spec.networkRef: NetworkLookup {ref["name"]} has no {tier} subnets')
    return s.get('vpcId') or net.get('vpcId'), subnets


def compose(c):
    s = {**MODULE_DEFAULTS, **{k: v for k, v in c.cloud_spec.items() if v is not None}}
    name = c.effective['name']
    region = s['region']
    engine = s['engine']
    memcached = engine == 'memcached'
    port = s.get('port') or (11211 if memcached else 6379)
    cluster_mode = s['clusterModeEnabled']
    rg_mode = s['createReplicationGroup']
    primary, secondary = s['createPrimaryGlobalReplicationGroup'], s['createSecondaryGlobalReplicationGroup']
    is_global = primary or secondary
    if s['multiAzEnabled'] and not cluster_mode and rg_mode and (s.get('numCacheClusters') or 1) < 2:
        raise ValueError('spec.highAvailability / aws.multiAzEnabled needs at least one replica (spec.replicas >= 1)')

    network = _network(c, s)
    if network is None:
        return  # base keeps live resources and reports the dependency
    vpc_id, subnet_ids = network

    def mr(key, kind, api, for_provider, tags=True):
        r = c.resources[key](kind, api)
        fp = {'region': region, **for_provider}
        if tags:
            # per-resource tags (securityGroupTags, rule/log-group tags) over spec.tags; org tags always win
            fp['tags'] = {**c.tags, **fp.get('tags', {}), **org_tags(c.xr_namespace, c.xr_name)}
        r.spec.forProvider = _clean(fp)
        return r

    # --- security group + rules ---------------------------------------------------------------
    sg_ids = list(s.get('securityGroupIds') or [])
    sg = None
    if s['createSecurityGroup']:
        sg = mr('security-group', 'SecurityGroup', EC2, {
            'name': s.get('securityGroupName') or name, 'description': s.get('securityGroupDescription'),
            'vpcId': vpc_id, 'tags': s.get('securityGroupTags') or {}})
        sg_id = sg.status.atProvider.id  # unknown until created: dependants wait
        for key, rule in (s.get('securityGroupRules') or {}).items():
            egress = rule.get('type', 'ingress') == 'egress'
            r = mr(f'sg-rule-{key}', 'SecurityGroupEgressRule' if egress else 'SecurityGroupIngressRule', EC2, {
                'ipProtocol': rule.get('ipProtocol', 'tcp'), 'cidrIpv4': rule.get('cidrIpv4'),
                'cidrIpv6': rule.get('cidrIpv6'), 'description': rule.get('description'),
                'fromPort': rule.get('fromPort', None if egress else port),
                'toPort': rule.get('toPort', None if egress else port),
                'prefixListId': rule.get('prefixListId'),
                'tags': {**(s.get('securityGroupTags') or {}), **(rule.get('tags') or {})}})
            r.spec.forProvider.securityGroupId = sg_id
            if rule.get('referencedSecurityGroupId') == 'self':
                r.spec.forProvider.referencedSecurityGroupId = sg_id
            elif rule.get('referencedSecurityGroupId'):
                r.spec.forProvider.referencedSecurityGroupId = rule['referencedSecurityGroupId']

    # --- subnet group ---------------------------------------------------------------------------
    subnet_group = s.get('subnetGroupName')
    sn = None
    if s['createSubnetGroup']:
        subnet_group = s.get('subnetGroupName') or name
        sn = mr('subnet-group', 'SubnetGroup', EC, {
            'description': s.get('subnetGroupDescription') or 'ElastiCache subnet group', 'subnetIds': subnet_ids})
        _external(sn, subnet_group)

    # --- parameter group ------------------------------------------------------------------------
    parameter_group = s.get('parameterGroupName')
    pg = None
    if s['createParameterGroup']:
        family = s['parameterGroupFamily']
        parameter_group = s.get('parameterGroupName') or f'{name}-{family.replace(".", "-")}'
        own = list(s.get('parameters') or [])
        root = [{'name': k, 'value': str(v)} for k, v in (c.effective.get('parameters') or {}).items()
                if k not in {p['name'] for p in own}]  # spec.parameters, merged by name: aws.parameters wins
        params = ([{'name': 'cluster-enabled', 'value': 'yes'}] if cluster_mode else []) + root + own
        # keyed by family: a new family is a new group (module: create_before_destroy)
        pg = mr(f'parameter-group-{family.replace(".", "-")}', 'ParameterGroup', EC, {
            'name': parameter_group, 'family': family,
            'description': s.get('parameterGroupDescription') or 'ElastiCache parameter group',
            'parameter': [{'name': p['name'], 'value': p['value']} for p in params]})
        _external(pg, parameter_group)

    # --- CloudWatch log groups for log delivery (not memcached) -----------------------------------
    log_groups = {}
    logs = {} if memcached else (s.get('logDeliveryConfiguration') or {})
    for key, cfg in logs.items():
        if cfg.get('createCloudwatchLogGroup', True) and cfg.get('destinationType') == 'cloudwatch-logs':
            group = f'/aws/elasticache/{cfg.get("cloudwatchLogGroupName") or name}'
            lg = mr(f'log-group-{key}', 'Group', LOGS, {
                'retentionInDays': cfg.get('cloudwatchLogGroupRetentionInDays', 14),
                'kmsKeyId': cfg.get('cloudwatchLogGroupKmsKeyId'), 'skipDestroy': cfg.get('cloudwatchLogGroupSkipDestroy'),
                'logGroupClass': cfg.get('cloudwatchLogGroupClass'), 'tags': cfg.get('tags') or {}})
            _external(lg, group)
            log_groups[key] = lg

    def log_delivery(r):
        entries = []
        for key, cfg in logs.items():
            entries.append(_clean({'destinationType': cfg.get('destinationType'), 'logFormat': cfg.get('logFormat'),
                                   'logType': cfg.get('logType', key), 'destination': cfg.get('destination')}))
        if entries:
            r.spec.forProvider.logDeliveryConfiguration = entries
            for i, key in enumerate(logs):
                if key in log_groups:
                    r.spec.forProvider.logDeliveryConfiguration[i].destination = log_groups[key].status.atProvider.id

    final_snapshot = None
    if not memcached and c.deletion_policy != 'Force':
        final_snapshot = s.get('finalSnapshotIdentifier') or (f'{name}-final' if c.deletion_policy == 'Delete' else None)

    def wire(r, use_sg=True, use_subnets=True, use_pg=True):
        """Set references to resources created here (unknown until they exist, so r waits)."""
        if use_sg:
            if sg is not None:
                r.spec.forProvider.securityGroupIds = sg_ids + [sg.status.atProvider.id]
            elif sg_ids:
                r.spec.forProvider.securityGroupIds = sg_ids
        if use_subnets:
            if sn is not None:
                r.spec.forProvider.subnetGroupName = sn.status.atProvider.id
            elif subnet_group:
                r.spec.forProvider.subnetGroupName = subnet_group
        if use_pg:
            if pg is not None:
                r.spec.forProvider.parameterGroupName = pg.status.atProvider.id
            elif parameter_group:
                r.spec.forProvider.parameterGroupName = parameter_group

    # --- replication group ----------------------------------------------------------------------
    rg = None
    if rg_mode:
        at_rest = s['atRestEncryptionEnabled']
        fp = {
            'applyImmediately': s.get('applyImmediately'),
            'atRestEncryptionEnabled': None if secondary else str(at_rest).lower(),
            'authTokenUpdateStrategy': s.get('authTokenUpdateStrategy'),
            'authTokenSecretRef': s.get('authTokenSecretRef'),
            'autoMinorVersionUpgrade': None if s.get('autoMinorVersionUpgrade') is None else str(s['autoMinorVersionUpgrade']).lower(),
            'automaticFailoverEnabled': True if (s['multiAzEnabled'] or cluster_mode) else s.get('automaticFailoverEnabled'),
            'clusterMode': s.get('clusterMode'),
            'dataTieringEnabled': s.get('dataTieringEnabled'),
            'description': s.get('description') or ('Global replication group' if is_global else 'Replication group'),
            'engine': None if secondary else engine,
            'engineVersion': None if secondary else s.get('engineVersion'),
            'finalSnapshotIdentifier': final_snapshot,
            'globalReplicationGroupId': s.get('globalReplicationGroupId') if (secondary or not is_global) else None,
            'ipDiscovery': s.get('ipDiscovery'),
            'kmsKeyId': s.get('kmsKeyArn') if at_rest else None,
            'maintenanceWindow': s.get('maintenanceWindow'),
            'multiAzEnabled': s['multiAzEnabled'],
            'networkType': s.get('networkType'),
            'nodeType': s.get('nodeType'),
            'notificationTopicArn': s.get('notificationTopicArn'),
            'numCacheClusters': None if cluster_mode else s.get('numCacheClusters'),
            'numNodeGroups': s.get('numNodeGroups') if (cluster_mode and not secondary) else None,
            'port': port,
            'preferredCacheClusterAzs': s.get('preferredCacheClusterAzs'),
            'replicasPerNodeGroup': s.get('replicasPerNodeGroup'),
            'securityGroupNames': None if secondary else s.get('securityGroupNames'),
            'snapshotArns': None if secondary else s.get('snapshotArns'),
            'snapshotName': None if secondary else s.get('snapshotName'),
            'snapshotRetentionLimit': s.get('snapshotRetentionLimit'),
            'snapshotWindow': s.get('snapshotWindow'),
            'transitEncryptionEnabled': None if secondary else s['transitEncryptionEnabled'],
            'transitEncryptionMode': None if is_global else s.get('transitEncryptionMode'),
            'userGroupIds': s.get('userGroupIds'),
        }
        rg = mr('replication-group', 'ReplicationGroup', EC, fp)
        _external(rg, name)
        if not memcached:
            log_delivery(rg)
        wire(rg, use_pg=not secondary)

    if primary and rg is not None:
        g = mr('global-replication-group', 'GlobalReplicationGroup', EC, {
            'automaticFailoverEnabled': s.get('automaticFailoverEnabled'), 'cacheNodeType': s.get('nodeType'),
            'engineVersion': s.get('engineVersion'),
            'globalReplicationGroupIdSuffix': s.get('globalReplicationGroupIdSuffix') or name,
            'globalReplicationGroupDescription': s.get('description') or 'Global replication group'}, tags=False)
        g.spec.forProvider.primaryReplicationGroupId = rg.status.atProvider.id
        if pg is not None:
            g.spec.forProvider.parameterGroupName = pg.status.atProvider.id
        elif parameter_group:
            g.spec.forProvider.parameterGroupName = parameter_group

    # --- cluster (standalone, or a member of the replication group) ------------------------------
    if s['createCluster']:
        member = rg is not None
        if member:
            fp = {'applyImmediately': s.get('applyImmediately'), 'availabilityZone': s.get('availabilityZone'),
                  'finalSnapshotIdentifier': final_snapshot, 'ipDiscovery': s.get('ipDiscovery'),
                  'networkType': s.get('networkType'), 'outpostMode': s.get('outpostMode'),
                  'preferredAvailabilityZones': s.get('preferredAvailabilityZones'),
                  'preferredOutpostArn': s.get('preferredOutpostArn')}
        else:
            fp = {
                'applyImmediately': s.get('applyImmediately'),
                'autoMinorVersionUpgrade': None if s.get('autoMinorVersionUpgrade') is None else str(s['autoMinorVersionUpgrade']).lower(),
                'availabilityZone': s.get('availabilityZone'), 'azMode': s.get('azMode'), 'engine': engine,
                'engineVersion': s.get('engineVersion'), 'finalSnapshotIdentifier': final_snapshot,
                'ipDiscovery': s.get('ipDiscovery'), 'maintenanceWindow': s.get('maintenanceWindow'),
                'networkType': s.get('networkType'), 'nodeType': s.get('nodeType'),
                'notificationTopicArn': s.get('notificationTopicArn'), 'numCacheNodes': s['numCacheNodes'],
                'outpostMode': s.get('outpostMode'), 'port': port,
                'preferredAvailabilityZones': s.get('preferredAvailabilityZones'),
                'preferredOutpostArn': s.get('preferredOutpostArn'), 'snapshotArns': s.get('snapshotArns'),
                'snapshotName': s.get('snapshotName'), 'snapshotRetentionLimit': s.get('snapshotRetentionLimit'),
                'snapshotWindow': s.get('snapshotWindow'),
                'transitEncryptionEnabled': s['transitEncryptionEnabled'] if memcached else None}
        cl = mr('cluster', 'Cluster', EC, fp)
        _external(cl, f'{name}-member' if member else name)
        if member:
            cl.spec.forProvider.replicationGroupId = rg.status.atProvider.id
        else:
            if not memcached:
                log_delivery(cl)
            wire(cl)

    endpoint, reader = _publish_status(c, rg, sg, sn, pg, log_groups, port)
    cl = c.resources['cluster'] if 'cluster' in c.resources and rg is None else None
    maintenance.aws(c, region, replication_group=plain(rg.observed.status.atProvider.id) if rg is not None else None,
                    cluster=plain(cl.observed.status.atProvider.id) if cl is not None else None)
    ref = s.get('authTokenSecretRef')
    token = c.secret_value(ref['name'], ref['key']) if ref else None
    c.publish_connection(common.connection(engine, region, s['transitEncryptionEnabled'], endpoint, reader, token), required=('CACHE_HOST',))


def _publish_status(c, rg, sg, sn, pg, log_groups, port):
    """status.aws: the module's outputs, camelCased, from what the provider observed."""
    out = {}

    def put(key, resource, field):
        if resource is not None and resource.observed.status.atProvider[field]:
            out[key] = resource.observed.status.atProvider[field]

    for key, field in (('replicationGroupArn', 'arn'), ('replicationGroupId', 'id'),
                       ('replicationGroupPrimaryEndpointAddress', 'primaryEndpointAddress'),
                       ('replicationGroupReaderEndpointAddress', 'readerEndpointAddress'),
                       ('replicationGroupConfigurationEndpointAddress', 'configurationEndpointAddress'),
                       ('replicationGroupPort', 'port'), ('replicationGroupMemberClusters', 'memberClusters'),
                       ('replicationGroupEngineVersionActual', 'engineVersionActual')):
        put(key, rg, field)
    cl = c.resources['cluster'] if 'cluster' in c.resources else None
    for key, field in (('clusterArn', 'arn'), ('clusterAddress', 'clusterAddress'),
                       ('clusterConfigurationEndpoint', 'configurationEndpoint'), ('clusterCacheNodes', 'cacheNodes'),
                       ('clusterEngineVersionActual', 'engineVersionActual')):
        put(key, cl, field)
    g = c.resources['global-replication-group'] if 'global-replication-group' in c.resources else None
    put('globalReplicationGroupId', g, 'globalReplicationGroupId')
    put('globalReplicationGroupArn', g, 'arn')
    put('parameterGroupId', pg, 'id')
    put('parameterGroupArn', pg, 'arn')
    put('subnetGroupName', sn, 'id')
    put('securityGroupId', sg, 'id')
    put('securityGroupArn', sg, 'arn')
    for key, value in out.items():
        c.status.aws[key] = value
    # the portable endpoints (status.endpoint/readerEndpoint), same paths on every cloud
    address = (out.get('replicationGroupConfigurationEndpointAddress') or out.get('replicationGroupPrimaryEndpointAddress')
               or out.get('clusterAddress'))
    endpoint = {'address': address, 'port': out.get('replicationGroupPort') or port} if address else None
    reader = ({'address': out['replicationGroupReaderEndpointAddress'], 'port': out.get('replicationGroupPort') or port}
              if out.get('replicationGroupReaderEndpointAddress') else None)
    if endpoint:
        c.status.endpoint = endpoint
    if reader:
        c.status.readerEndpoint = reader
    return endpoint, reader
    for key, lg in log_groups.items():
        if lg.observed.status.atProvider.arn:
            c.status.aws.cloudwatchLogGroups[key] = lg.observed.status.atProvider.arn
