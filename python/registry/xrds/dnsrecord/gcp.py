"""GCP rendering for DnsRecord: one Cloud DNS RecordSet, as one entry of terraform-google-modules/cloud-dns/google
7.2.1 `recordsets` in an existing zone (from a ZoneLookup or gcp.managedZone + gcp.domain).

c.cloud_spec already has Guardrail defaults/locks and the root fields (type, ttl, records) applied. managementPolicies
and providerConfigRef are applied by RegistryComposite afterwards. Record sets carry no labels.
"""
from registry.core.base import plain
from registry.xrds.topic.gcp import _clean

from . import zone as z

DNS = 'dns.gcp.m.upbound.io/v1beta1'


def compose(c):
    s = c.cloud_spec
    setting = c.setting('gcpProject')  # read every pass: reading a setting is itself a requirement
    found = z.resolve(c, 'gcp')
    if found is None:
        return  # the base keeps the live record set and reports the ZoneLookup
    domain, project = found['domain'], found.get('project') or setting
    policy = s.get('routingPolicy')
    if not s.get('records') and not policy:
        raise ValueError('spec.records: a record set needs values (or a gcp.routingPolicy)')
    # module: name != "" ? "<name>.<domain>" : domain; without gcp.name, spec.recordName
    name = z.relative(s['name'], domain) if s.get('name') is not None else z.fqdn(c.effective['recordName'], domain)

    r = c.resources['record']('RecordSet', DNS)
    r.spec.forProvider = _clean({
        'project': project, 'managedZone': found['managedZone'], 'name': f'{name}.', 'type': s['type'],
        'ttl': s.get('ttl', z.DEFAULT_TTL), 'rrdatas': s.get('records'),
        'routingPolicy': policy and {
            'wrr': [{'weight': w['weight'], 'rrdatas': w['records']} for w in policy.get('wrr') or []] or None,
            'geo': [{'location': g['location'], 'rrdatas': g['records']} for g in policy.get('geo') or []] or None}})

    obs = plain(r.observed.status.atProvider) or {}
    last = c.observed_status.get('gcp') or {}
    zone_path = f'projects/{project}/managedZones/{found["managedZone"]}' if project else found['managedZone']
    outputs = {'id': obs.get('id') or last.get('id'), 'name': f'{name}.', 'type': s['type'],
               'managedZone': found['managedZone'], 'project': project}
    for k, v in outputs.items():
        if v:
            c.status.gcp[k] = v
    c.status.zoneId = zone_path
    c.status.fqdn = name
    c.publish_connection({'DNSRECORD_FQDN': name}, required=('DNSRECORD_FQDN',))
