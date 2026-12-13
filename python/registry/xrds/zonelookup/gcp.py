"""GCP ZoneLookup: find exactly one Cloud DNS managed zone, by its name and/or DNS name, and publish what
data "google_dns_managed_zone" / terraform-google-modules/cloud-dns output.

Data source: composes nothing. Calls the Cloud DNS REST API from the function (google-auth), at most once per
CHECK_INTERVAL for an unchanged spec.
"""
from registry.xrds.networklookup.gcp import GCPError, _get
from registry.xrds.networklookup.poll import NotExactlyOne, poll

DNS = 'https://dns.googleapis.com/dns/v1'
SCOPE = 'https://www.googleapis.com/auth/ndev.clouddns.readonly'


def dns_name(name: str) -> str:
    """example.com / Example.COM. -> example.com. (Cloud DNS names end in a dot and are case-insensitive)."""
    return name.rstrip('.').lower() + '.'


def _list(project: str, name: str) -> list[dict]:
    out, token = [], None
    while True:
        page = _get(f'{DNS}/projects/{project}/managedZones',
                    {'dnsName': name, **({'pageToken': token} if token else {})}, scope=SCOPE) or {}
        out += page.get('managedZones') or []
        token = page.get('nextPageToken')
        if not token:
            return out


def lookup(s: dict, project: str) -> dict:
    what = ', '.join(f'{label} {value}' for label, value in
                     (('name', s.get('name')), ('dnsName', s.get('dnsName')), ('visibility', s.get('visibility'))) if value)
    if s.get('name'):
        got = _get(f'{DNS}/projects/{project}/managedZones/{s["name"]}', scope=SCOPE)
        zones = [got] if got else []
    else:
        zones = _list(project, dns_name(s['dnsName']))
    if s.get('dnsName'):
        zones = [z for z in zones if dns_name(z.get('dnsName', '')) == dns_name(s['dnsName'])]
    if s.get('visibility'):
        zones = [z for z in zones if z.get('visibility', 'public') == s['visibility']]
    if len(zones) != 1:
        raise NotExactlyOne(f'{len(zones)} zones match {what} in project {project}; need exactly one')
    z = zones[0]
    return {
        'managedZone': z['name'],
        'id': f'projects/{project}/managedZones/{z["name"]}',
        'managedZoneId': str(z.get('id', '')),
        'dnsName': z['dnsName'],
        'nameServers': z.get('nameServers') or [],
        'visibility': z.get('visibility', 'public'),
        'description': z.get('description', ''),
        'project': project,
    }


def compose(c):
    s = c.cloud_spec
    project = s.get('project') or c.setting('gcpProject')  # before poll: reading a setting is itself a requirement
    if not project and not c.requirements_pending:
        c.status.found = False
        c.status.message = 'set spec.gcp.project or the registry setting gcpProject (chart value gcp.project)'
        c.ready = False
        return
    poll(c, 'gcp', {k: s.get(k) for k in ('name', 'dnsName', 'visibility')} | {'project': project},
         lambda: lookup(s, project), (GCPError,), lambda out: f'{out["dnsName"]} ({out["id"]})')
