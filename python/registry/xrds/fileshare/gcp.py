"""GCP rendering for FileShare: one google_filestore_instance (filestore.gcp.m.upbound.io Instance).

No registry-published Filestore module exists: every argument of the resource is modelled, with the defaults and
outputs of GoogleCloudPlatform/terraform-google-cloud-filestore 0.3.0. Design: docs/superpowers/specs/2026-12-12-fileshare-design.md.
"""
from registry.core.base import plain
from registry.xrds.database.aws import _clean

API = 'filestore.gcp.m.upbound.io/v1beta1'

# GoogleCloudPlatform/terraform-google-cloud-filestore 0.3.0 defaults (camelCased). Never in the schema.
MODULE_DEFAULTS = {'tier': 'REGIONAL', 'protocol': 'NFS_V3', 'capacityGb': 1024, 'shareName': 'vol1', 'network': 'default',
                   'networkModes': ['MODE_IPV4'], 'connectMode': 'DIRECT_PEERING'}


def _network(c, project):
    """The network from spec.networkRef (its name in this project, else its full id); '' without a ref. None = waiting."""
    ref = c.effective.get('networkRef')
    if not ref:
        return ''
    st = c.require('NetworkLookup', ref['name'])
    if st is None:
        return None
    net = st.get('gcp') or {}
    if not net.get('networkId'):
        raise ValueError(f'spec.networkRef: NetworkLookup {ref["name"]} has no GCP network (is it a provider: gcp lookup?)')
    same = not net.get('projectId') or not project or net['projectId'] == project
    return net.get('networkName') if same and net.get('networkName') else net['networkId']  # Shared VPC: full id


def _deletion(c, raw) -> bool:
    """deletionProtectionEnabled from deletionPolicy; an explicit contradicting value is rejected."""
    protect = c.deletion_policy == 'Retain'
    if raw.get('deletionProtectionEnabled') is not None and raw['deletionProtectionEnabled'] != protect:
        raise ValueError(f'spec.gcp.deletionProtectionEnabled {raw["deletionProtectionEnabled"]} contradicts deletionPolicy '
                         f'{c.deletion_policy} (Retain turns protection on, Delete/Force off)')
    return protect


def compose(c):
    raw = {k: v for k, v in c.cloud_spec.items() if v is not None}
    s = {**MODULE_DEFAULTS, **raw}
    name = c.effective['name']
    project = c.setting('gcpProject')
    protect = _deletion(c, raw)
    net = _network(c, project)
    if net is None:
        return  # the base keeps live resources and reports the dependency

    r = c.resources['instance']('Instance', API)
    r.spec.forProvider = _clean({
        'project': project, 'location': s['location'], 'tier': s['tier'], 'protocol': s['protocol'],
        'description': s.get('description'), 'kmsKeyName': s.get('kmsKeyName'), 'labels': dict(c.tags),
        'tags': s.get('tags'),
        'fileShares': {'capacityGb': s['capacityGb'], 'name': s['shareName'], 'nfsExportOptions': s.get('nfsExportOptions'),
                       'sourceBackup': s.get('sourceBackup'), 'sourceBackupdrBackup': s.get('sourceBackupdrBackup')},
        'networks': [{'network': raw.get('network') or net or s['network'], 'modes': s['networkModes'],
                      'connectMode': s['connectMode'], 'reservedIpRange': s.get('reservedIpRange'),
                      'pscConfig': s.get('pscConfig')}],
        'performanceConfig': s.get('performanceConfig'), 'directoryServices': s.get('directoryServices'),
        'initialReplication': s.get('initialReplication'), 'desiredReplicaState': s.get('desiredReplicaState'),
        'deletionProtectionEnabled': protect,
        'deletionProtectionReason': s.get('deletionProtectionReason') if protect else None})
    r.metadata.annotations['crossplane.io/external-name'] = name

    obs = plain(r.observed.status.atProvider) or {}
    last = c.observed_status.get('gcp') or {}
    ip = next(iter(((obs.get('networks') or [{}])[0] or {}).get('ipAddresses') or []), None) or last.get('instanceIpAddress')
    share = s['shareName']
    mount = f'{ip}:/{share}' if ip else None
    outputs = {'instanceId': obs.get('id') or last.get('instanceId'), 'instanceName': name if (obs or last) else None,
               'instanceIpAddress': ip, 'kmsKeyName': s.get('kmsKeyName'), 'location': s['location'],
               'shareName': share, 'mountPoint': mount}
    for k, v in outputs.items():
        if v not in (None, ''):
            c.status.gcp[k] = v
    if ip:
        c.status.endpoint = {'address': ip, 'path': f'/{share}'}
    c.publish_connection({'FILESHARE_ID': outputs['instanceId'], 'FILESHARE_IP': ip, 'FILESHARE_SHARE_NAME': share,
                          'FILESHARE_MOUNT': mount, 'FILESHARE_LOCATION': s['location']},
                         required=('FILESHARE_IP',))
