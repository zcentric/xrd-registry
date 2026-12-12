"""GCP NetworkLookup: find exactly one VPC network and publish what terraform-google-modules/network would output.

Data source: composes nothing. Calls the Compute REST API from the function (google-auth for credentials:
Workload Identity on GKE, GOOGLE_APPLICATION_CREDENTIALS elsewhere), at most once per CHECK_INTERVAL.
"""
from .poll import NotExactlyOne, poll

COMPUTE = 'https://compute.googleapis.com/compute/v1'


class GCPError(Exception):
    pass


def _get(url: str, params: dict | None = None, scope: str = 'https://www.googleapis.com/auth/compute.readonly') -> dict | None:
    """GET a Google API URL as JSON; None on 404."""
    import google.auth
    from google.auth.exceptions import GoogleAuthError
    from google.auth.transport.requests import AuthorizedSession
    import requests
    try:
        creds, _ = google.auth.default(scopes=[scope])
        resp = AuthorizedSession(creds).get(url, params=params, timeout=20)
    except (GoogleAuthError, requests.RequestException) as e:
        raise GCPError(str(e)) from e
    if resp.status_code == 404:
        return None
    if resp.status_code != 200:
        raise GCPError(f'{resp.status_code} {resp.text[:300]}')
    return resp.json()


def _pages(url: str, params: dict) -> list[dict]:
    """Every item of an aggregated list: {'items': {'regions/x': {'subnetworks': [...]}}}."""
    out, token = [], None
    while True:
        page = _get(url, {**params, **({'pageToken': token} if token else {})}) or {}
        for scoped in (page.get('items') or {}).values():
            out.extend(scoped.get('subnetworks') or [])
        token = page.get('nextPageToken')
        if not token:
            return out


def lookup(s: dict, project: str) -> dict:
    net = _get(f'{COMPUTE}/projects/{project}/global/networks/{s["name"]}')
    if net is None:
        raise NotExactlyOne(f'0 networks named {s["name"]} in project {project}; need exactly one')
    subnets = sorted(_pages(f'{COMPUTE}/projects/{project}/aggregated/subnetworks',
                            {'filter': f'network = "{net["selfLink"]}"'}),
                     key=lambda x: (x['region'], x['name']))
    region = lambda x: x['region'].rsplit('/', 1)[-1]  # noqa: E731
    return {
        'networkName': net['name'],
        'networkId': f'projects/{project}/global/networks/{net["name"]}',
        'networkSelfLink': net['selfLink'],
        'projectId': project,
        'subnetsNames': [x['name'] for x in subnets],
        'subnetsIds': [f'projects/{project}/regions/{region(x)}/subnetworks/{x["name"]}' for x in subnets],
        'subnetsIps': [x['ipCidrRange'] for x in subnets],
        'subnetsRegions': [region(x) for x in subnets],
        'subnetsSelfLinks': [x['selfLink'] for x in subnets],
        'subnetsPrivateAccess': [bool(x.get('privateIpGoogleAccess')) for x in subnets],
        'subnetsSecondaryRanges': [x.get('secondaryIpRanges') or [] for x in subnets],
    }


def compose(c):
    s = c.cloud_spec
    project = s.get('project') or c.setting('gcpProject')  # before poll: reading a setting is itself a requirement
    if not project and not c.requirements_pending:
        c.status.found = False
        c.status.message = 'set spec.gcp.project or the registry setting gcpProject (chart value gcp.project)'
        c.ready = False
        return
    poll(c, 'gcp', {'name': s.get('name'), 'project': project}, lambda: lookup(s, project), (GCPError,),
         lambda out: out['networkId'])
