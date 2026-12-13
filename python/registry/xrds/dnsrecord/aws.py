"""AWS rendering for DnsRecord: one Route53 Record, as one entry of terraform-aws-modules/route53/aws 6.5.1 `records`
with create_zone = false (the zone comes from a ZoneLookup or aws.zoneId).

c.cloud_spec already has Guardrail defaults/locks and the root fields (type, ttl, records) applied. managementPolicies
and providerConfigRef are applied by RegistryComposite afterwards. Route53 records carry no tags.
"""
from registry.core.base import plain
from registry.xrds.topic.gcp import _clean

from . import zone as z

ROUTE53 = 'route53.aws.m.upbound.io/v1beta1'

# Module defaults (camelCased) of a records entry. Never in the schema: Guardrails must see unset as unset.
MODULE_DEFAULTS = {'alias': {'evaluateTargetHealth': False}}


def compose(c):
    s = c.cloud_spec
    found = z.resolve(c, 'aws')
    if found is None:
        return  # the base keeps the live record and reports the ZoneLookup
    zone_id, domain = found['zoneId'], found['domain']
    alias = s.get('alias')
    if alias and s.get('records'):
        raise ValueError('spec.records / aws.records: an alias record has no values (Route53 answers with the alias target)')
    if not alias and not s.get('records'):
        raise ValueError('spec.records: a record needs values (or an aws.alias)')
    # module: coalesce(full_name, "<name>.<zone>"); without either, spec.recordName
    if s.get('fullName'):
        name = s['fullName'].rstrip('.')
    elif s.get('name') is not None:
        name = z.relative(s['name'], domain)
    else:
        name = z.fqdn(c.effective['recordName'], domain)
    geo = s.get('geoproximityRoutingPolicy')
    if geo and geo.get('coordinates'):  # the module takes numbers, the MR strings
        geo = {**geo, 'coordinates': [{k: str(v) for k, v in p.items()} for p in geo['coordinates']]}

    r = c.resources['record']('Record', ROUTE53)
    r.spec.forProvider = _clean({
        'zoneId': zone_id, 'name': name, 'type': s['type'],
        'ttl': None if alias else s.get('ttl', z.DEFAULT_TTL),
        'records': s.get('records'),
        'alias': alias and {**MODULE_DEFAULTS['alias'], **alias,
                            'zoneId': zone_id if alias['zoneId'] == 'self' else alias['zoneId']},
        'allowOverwrite': s.get('allowOverwrite'), 'setIdentifier': s.get('setIdentifier'),
        'healthCheckId': s.get('healthCheckId'), 'multivalueAnswerRoutingPolicy': s.get('multivalueAnswerRoutingPolicy'),
        'cidrRoutingPolicy': s.get('cidrRoutingPolicy'), 'failoverRoutingPolicy': s.get('failoverRoutingPolicy'),
        'geolocationRoutingPolicy': s.get('geolocationRoutingPolicy'), 'geoproximityRoutingPolicy': geo,
        'latencyRoutingPolicy': s.get('latencyRoutingPolicy'), 'weightedRoutingPolicy': s.get('weightedRoutingPolicy')})

    obs = plain(r.observed.status.atProvider) or {}
    last = c.observed_status.get('aws') or {}
    fqdn = (obs.get('fqdn') or last.get('fqdn') or (name if domain else None) or '').rstrip('.') or None
    outputs = {'id': obs.get('id') or last.get('id'), 'fqdn': fqdn, 'name': name, 'type': s['type'], 'zoneId': zone_id}
    for k, v in outputs.items():
        if v:
            c.status.aws[k] = v
    c.status.zoneId = zone_id
    if fqdn:
        c.status.fqdn = fqdn
    c.publish_connection({'DNSRECORD_FQDN': fqdn}, required=('DNSRECORD_FQDN',))
