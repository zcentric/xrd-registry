"""AWS rendering for FileShare. Mirrors terraform-aws-modules/efs/aws 2.2.1 main.tf, resource by resource.

c.cloud_spec already has Guardrail defaults/locks and the root fields applied. managementPolicies and
providerConfigRef are applied by RegistryComposite afterwards. Design: docs/superpowers/specs/2026-12-12-fileshare-design.md.
"""
import json

from registry.core.base import plain
from registry.core.tags import org_tags
from registry.xrds.database.aws import _clean
from registry.xrds.queue.aws import _docs, _merge, _statement

EFS = 'efs.aws.m.upbound.io/v1beta1'
EC2 = 'ec2.aws.m.upbound.io/v1beta1'

# Module variable defaults (camelCased; hack/tfschema.py … defaults). Never in the schema.
MODULE_DEFAULTS = {
    'encrypted': True, 'attachPolicy': True, 'denyNonsecureTransport': True, 'denyNonsecureTransportViaMountTarget': True,
    'createSecurityGroup': True, 'createBackupPolicy': True, 'enableBackupPolicy': True,
    'createReplicationConfiguration': False}
NFS_PORT = 2049  # the module's rule from_port / to_port default
CLIENT_ACTIONS = ['elasticfilesystem:ClientRootAccess', 'elasticfilesystem:ClientWrite', 'elasticfilesystem:ClientMount']


def policy(s, arn):
    """The module's aws_iam_policy_document: source documents <- statements <- override documents."""
    out = []
    _merge(out, _docs('sourcePolicyDocuments', s.get('sourcePolicyDocuments')))
    own = [_statement(k, v, arn) for k, v in (s.get('policyStatements') or {}).items()]
    if s['denyNonsecureTransport']:
        own.append({'Sid': 'NonSecureTransport', 'Effect': 'Deny', 'Principal': {'AWS': '*'}, 'Action': '*', 'Resource': arn,
                    'Condition': {'Bool': {'aws:SecureTransport': 'false'}}})
    if s['denyNonsecureTransportViaMountTarget']:
        own.append({'Sid': 'NonSecureTransportAccessedViaMountTarget', 'Effect': 'Allow', 'Principal': {'AWS': '*'},
                    'Action': CLIENT_ACTIONS, 'Resource': arn,
                    'Condition': {'Bool': {'elasticfilesystem:AccessedViaMountTarget': 'true'}}})
    _merge(out, own)
    _merge(out, _docs('overridePolicyDocuments', s.get('overridePolicyDocuments')))
    return out


def _network(c, raw):
    """{'vpcId', 'subnets'} from spec.networkRef; {} without one. None = waiting for the lookup."""
    ref = c.effective.get('networkRef')
    if not ref:
        return {}
    st = c.require('NetworkLookup', ref['name'])
    if st is None:
        return None
    net = st.get('aws') or {}
    tier = ref.get('subnets') or 'private'
    subnets = net.get(f'{tier}Subnets') or []
    if not subnets and not raw.get('mountTargets'):
        raise ValueError(f'spec.networkRef: NetworkLookup {ref["name"]} has no {tier} subnets')
    return {'vpcId': net.get('vpcId'), 'subnets': subnets}


def compose(c):
    raw = {k: v for k, v in c.cloud_spec.items() if v is not None}
    s = {**MODULE_DEFAULTS, **raw}
    region, name = s['region'], c.effective['name']
    if s.get('kmsKeyArn') and not s['encrypted']:
        raise ValueError('spec.aws.kmsKeyArn needs aws.encrypted: true (the module requires it)')
    if s.get('throughputMode') == 'provisioned' and s.get('provisionedThroughputInMibps') is None:
        raise ValueError('spec.aws.throughputMode provisioned needs aws.provisionedThroughputInMibps')
    if s['createReplicationConfiguration'] and not s.get('replicationConfigurationDestination'):
        raise ValueError('spec.aws.createReplicationConfiguration needs aws.replicationConfigurationDestination '
                         '(region or availabilityZoneName)')

    network = _network(c, raw)
    if network is None:
        return  # the base keeps live resources and reports the dependency
    mount_targets = raw.get('mountTargets')
    if mount_targets is None:
        if network and s.get('availabilityZoneName'):
            raise ValueError('spec.aws.availabilityZoneName (One Zone): set aws.mountTargets with the subnet in that zone; '
                             'networkRef would put a mount target in every zone')
        mount_targets = {sid: {'subnetId': sid} for sid in network.get('subnets') or []}

    def mr(key, kind, api, for_provider, tags=None):
        r = c.resources[key](kind, api)
        fp = {'region': region, **for_provider}
        if tags is not None:  # per-resource tags over spec.tags; org tags always win
            fp['tags'] = {**c.tags, **tags, **org_tags(c.xr_namespace, c.xr_name)}
        r.spec.forProvider = _clean(fp)
        return r

    # --- file system ---------------------------------------------------------------------------
    lifecycle = s.get('lifecyclePolicy') or {}
    fs = mr('file-system', 'FileSystem', EFS, {
        **{f: s.get(f) for f in ('availabilityZoneName', 'creationToken', 'performanceMode', 'encrypted',
                                 'provisionedThroughputInMibps', 'throughputMode', 'protection')},
        'kmsKeyId': s.get('kmsKeyArn'),
        # one block per set key, in Terraform's (sorted) map order
        'lifecyclePolicy': [{k: lifecycle[k]} for k in sorted(lifecycle) if lifecycle[k] is not None] or None},
        tags={'Name': name})
    fs_id = fs.status.atProvider.id  # unknown until created: dependants wait
    obs = plain(fs.observed.status.atProvider) or {}
    last = c.observed_status.get('aws') or {}
    arn = obs.get('arn') or last.get('arn')

    # --- file system policy (names the file system's ARN: follows once it exists) -------------
    if s['attachPolicy'] and arn:
        statements = policy(s, arn)
        if statements:  # an empty document is rejected by EFS
            fsp = mr('file-system-policy', 'FileSystemPolicy', EFS, {
                'bypassPolicyLockoutSafetyCheck': s.get('bypassPolicyLockoutSafetyCheck'),
                'policy': json.dumps({'Version': '2012-10-17', 'Statement': statements}, separators=(',', ':'))})
            fsp.spec.forProvider.fileSystemId = fs_id

    # --- security group + rules (only with mount targets, like the module) --------------------
    sg = None
    if s['createSecurityGroup'] and mount_targets:
        sg_name = s.get('securityGroupName') or name
        sg = mr('security-group', 'SecurityGroup', EC2, {
            'name': sg_name, 'description': s.get('securityGroupDescription'), 'revokeRulesOnDelete': True,
            'vpcId': s.get('securityGroupVpcId') or network.get('vpcId')}, tags={'Name': sg_name})
        sg_id = sg.status.atProvider.id
        for egress, field in ((False, 'securityGroupIngressRules'), (True, 'securityGroupEgressRules')):
            for key, rule in (s.get(field) or {}).items():
                proto = rule.get('ipProtocol') or 'tcp'
                ports = {} if proto == '-1' else {
                    'fromPort': rule['fromPort'] if rule.get('fromPort') is not None else NFS_PORT,
                    'toPort': rule['toPort'] if rule.get('toPort') is not None else NFS_PORT}
                r = mr(f'sg-{"egress" if egress else "ingress"}-{key}',
                       'SecurityGroupEgressRule' if egress else 'SecurityGroupIngressRule', EC2, {
                           'cidrIpv4': rule.get('cidrIpv4'), 'cidrIpv6': rule.get('cidrIpv6'),
                           'description': rule.get('description'), 'ipProtocol': proto,
                           'prefixListId': rule.get('prefixListId'), **ports},
                       tags={'Name': rule.get('name') or f'{sg_name}-{key}', **(rule.get('tags') or {})})
                r.spec.forProvider.securityGroupId = sg_id
                ref = rule.get('referencedSecurityGroupId')
                if ref:
                    r.spec.forProvider.referencedSecurityGroupId = sg_id if ref == 'self' else ref

    # --- mount targets -------------------------------------------------------------------------
    targets = {}
    for key, mt in mount_targets.items():
        r = mr(f'mount-target-{key}', 'MountTarget', EFS, {
            'subnetId': mt['subnetId'], 'ipAddress': mt.get('ipAddress'), 'ipAddressType': mt.get('ipAddressType'),
            'ipv6Address': mt.get('ipv6Address')})
        r.spec.forProvider.fileSystemId = fs_id
        extra = list(mt.get('securityGroups') or [])
        if sg is not None:
            r.spec.forProvider.securityGroups = [sg.status.atProvider.id] + extra  # waits for the group
        elif extra:
            r.spec.forProvider.securityGroups = extra
        targets[key] = plain(r.observed.status.atProvider) or {}

    # --- access points -------------------------------------------------------------------------
    points = {}
    for key, ap in (s.get('accessPoints') or {}).items():
        r = mr(f'access-point-{key}', 'AccessPoint', EFS, {
            'posixUser': ap.get('posixUser'), 'rootDirectory': ap.get('rootDirectory')},
            tags={**(ap.get('tags') or {}), 'Name': ap.get('name') or key})
        r.spec.forProvider.fileSystemId = fs_id
        points[key] = plain(r.observed.status.atProvider) or {}

    # --- backup policy, replication ------------------------------------------------------------
    if s['createBackupPolicy']:
        r = mr('backup-policy', 'BackupPolicy', EFS,
               {'backupPolicy': {'status': 'ENABLED' if s['enableBackupPolicy'] else 'DISABLED'}})
        r.spec.forProvider.fileSystemId = fs_id
    replica = {}
    if s['createReplicationConfiguration']:
        r = mr('replication-configuration', 'ReplicationConfiguration', EFS,
               {'destination': s['replicationConfigurationDestination']})
        r.spec.forProvider.sourceFileSystemId = fs_id
        replica = (plain(r.observed.status.atProvider) or {}).get('destination') or {}

    # --- outputs (the module's) and the connection Secret ---------------------------------------
    dns = obs.get('dnsName') or last.get('dnsName')
    outputs = {
        'arn': arn, 'id': obs.get('id') or last.get('id'), 'dnsName': dns,
        'sizeInBytes': (obs.get('sizeInBytes') or [{}])[0].get('value'),
        'mountTargets': {k: {f: v.get(f) for f in ('id', 'dnsName', 'ipAddress', 'availabilityZoneName', 'networkInterfaceId')}
                         for k, v in targets.items() if v.get('id')} or None,
        'securityGroupId': plain(sg.observed.status.atProvider.id) if sg is not None else None,
        'securityGroupArn': plain(sg.observed.status.atProvider.arn) if sg is not None else None,
        'accessPoints': {k: {'id': v['id'], 'arn': v.get('arn')} for k, v in points.items() if v.get('id')} or None,
        'replicationConfigurationDestinationFileSystemId': replica.get('fileSystemId')}
    for k, v in outputs.items():
        if v not in (None, '', [], {}):
            c.status.aws[k] = v
    if dns:
        c.status.endpoint = {'address': dns, 'path': '/'}
    fs_id_value = outputs['id']
    values = {'FILESHARE_ID': fs_id_value, 'FILESHARE_DNS_NAME': dns, 'FILESHARE_REGION': region,
              'FILESHARE_MOUNT': f'{dns}:/' if dns else None}
    for key, ap in (outputs['accessPoints'] or {}).items():
        values[f'FILESHARE_ACCESS_POINT_{key.upper().replace("-", "_")}'] = ap['id']
    c.publish_connection(values, required=('FILESHARE_ID', 'FILESHARE_DNS_NAME'))
