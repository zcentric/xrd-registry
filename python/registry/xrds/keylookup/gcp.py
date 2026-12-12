"""GCP KeyLookup: one Cloud KMS crypto key, by project/location/keyRing/name (keys have a fixed path).

Data source: composes nothing. Calls the Cloud KMS REST API from the function (google-auth), at most once per
CHECK_INTERVAL. Only an ENCRYPT_DECRYPT key whose primary version is ENABLED counts as found.
"""
from registry.xrds.networklookup.gcp import GCPError, _get
from registry.xrds.networklookup.poll import NotExactlyOne, poll

KMS = 'https://cloudkms.googleapis.com/v1'
SCOPE = 'https://www.googleapis.com/auth/cloudkms'


def lookup(s: dict, project: str) -> dict:
    path = f'projects/{project}/locations/{s["location"]}/keyRings/{s["keyRing"]}/cryptoKeys/{s["name"]}'
    key = _get(f'{KMS}/{path}', scope=SCOPE)
    if key is None:
        raise NotExactlyOne(f'0 keys at {path}; need exactly one')
    primary = key.get('primary') or {}
    problems = [p for p, bad in (
        (f'its purpose is {key.get("purpose")}', key.get('purpose') != 'ENCRYPT_DECRYPT'),
        (f'its primary version is {primary.get("state") or "missing"}', primary.get('state') != 'ENABLED')) if bad]
    if problems:
        raise NotExactlyOne(f'key {path} can\'t encrypt data at rest: {"; ".join(problems)}')
    return {'keyName': key['name'], 'keyRing': s['keyRing'], 'location': s['location'], 'projectId': project,
            'primaryVersionState': primary['state'],
            'protectionLevel': (key.get('versionTemplate') or {}).get('protectionLevel') or primary.get('protectionLevel', '')}


def compose(c):
    s = c.cloud_spec
    project = s.get('project') or c.setting('gcpProject')  # before poll: reading a setting is itself a requirement
    if not project and not c.requirements_pending:
        c.status.found = False
        c.status.message = 'set spec.gcp.project or the registry setting gcpProject (chart value gcp.project)'
        c.ready = False
        return
    poll(c, 'gcp', {k: s.get(k) for k in ('location', 'keyRing', 'name')} | {'project': project},
         lambda: lookup(s, project), (GCPError,), lambda out: out['keyName'])
