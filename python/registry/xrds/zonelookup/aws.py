"""AWS ZoneLookup: find exactly one Route53 hosted zone, as data "aws_route53_zone" does (the zone lookup
terraform-aws-modules/route53 runs with create_zone = false), and publish that module's zone outputs.

Data source: composes nothing. Queries Route53 from the function, at most once per CHECK_INTERVAL for an unchanged
spec (the shared loop in networklookup/poll.py).
"""
from botocore.exceptions import BotoCoreError, ClientError

from registry.xrds.networklookup.poll import NotExactlyOne, poll


def _client(service: str, region: str):
    """boto3 client; credentials/endpoint from the function pod (IRSA, or AWS_ENDPOINT_URL locally)."""
    import boto3
    return boto3.client(service, region_name=region)


def domain(name: str) -> str:
    """example.com. / Example.COM -> example.com (Route53 names end in a dot and are case-insensitive)."""
    return name.rstrip('.').lower()


def _short(zone_id: str) -> str:
    return zone_id.rsplit('/', 1)[-1]  # /hostedzone/Z123 -> Z123


def _get(r53, zone_id: str) -> dict | None:
    try:
        return r53.get_hosted_zone(Id=zone_id)
    except ClientError as e:
        if e.response.get('Error', {}).get('Code') in ('NoSuchHostedZone', 'InvalidInput'):
            return None
        raise


def _by_name(r53, name: str) -> list[dict]:
    """Every zone named exactly `name` (public and private zones may share a name)."""
    want, out, kw = domain(name), [], {'DNSName': name}
    while True:
        page = r53.list_hosted_zones_by_name(**kw)
        out += [z for z in page['HostedZones'] if domain(z['Name']) == want]
        if not page.get('IsTruncated') or domain(page.get('NextDNSName', '')) != want:
            return out
        kw = {'DNSName': page['NextDNSName'], 'HostedZoneId': page['NextHostedZoneId']}


def _tags(r53, ids: list[str]) -> dict[str, dict]:
    out = {}
    for i in range(0, len(ids), 10):  # ListTagsForResources takes at most 10 ids
        for r in r53.list_tags_for_resources(ResourceType='hostedzone', ResourceIds=ids[i:i + 10])['ResourceTagSets']:
            out[r['ResourceId']] = {t['Key']: t['Value'] for t in r.get('Tags', [])}
    return out


def lookup(s: dict, partition: str) -> dict:
    r53 = _client('route53', s.get('region') or 'us-east-1')
    what = ', '.join(f'{label} {value}' for label, value in
                     (('id', s.get('zoneId')), ('name', s.get('name')), ('tags', s.get('tags')), ('vpc', s.get('vpcId')))
                     if value)
    details = {}  # zone Id -> GetHostedZone (name servers, VPCs)
    if s.get('zoneId'):
        got = _get(r53, s['zoneId'])
        zones = [got['HostedZone']] if got else []
        details = {z['Id']: got for z in zones}
        if s.get('name'):
            zones = [z for z in zones if domain(z['Name']) == domain(s['name'])]
    elif s.get('name'):
        zones = _by_name(r53, s['name'])
    else:
        zones = [z for page in r53.get_paginator('list_hosted_zones').paginate() for z in page['HostedZones']]
    # data "aws_route53_zone": private_zone defaults to false, except when the zone is named by id; vpc_id means private
    private = s.get('privateZone', True if s.get('vpcId') else None if s.get('zoneId') else False)
    if private is not None:
        zones = [z for z in zones if bool((z.get('Config') or {}).get('PrivateZone')) == private]
    if s.get('tags') and zones:
        tags = _tags(r53, [_short(z['Id']) for z in zones])
        zones = [z for z in zones if all(tags.get(_short(z['Id']), {}).get(k) == v for k, v in s['tags'].items())]
    if s.get('vpcId'):
        details = {z['Id']: details.get(z['Id']) or _get(r53, z['Id']) or {} for z in zones}
        zones = [z for z in zones if any(v.get('VPCId') == s['vpcId'] for v in details[z['Id']].get('VPCs', []))]
    if len(zones) != 1:
        kind = 'private ' if private else 'public ' if private is False else ''
        raise NotExactlyOne(f'{len(zones)} {kind}zones match {what}; need exactly one')
    z = zones[0]
    full = details.get(z['Id']) or _get(r53, z['Id']) or {}
    zid = _short(z['Id'])
    return {
        'zoneId': zid,
        'arn': f'arn:{partition}:route53:::hostedzone/{zid}',
        'name': domain(z['Name']),
        'nameServers': (full.get('DelegationSet') or {}).get('NameServers', []),
        'privateZone': bool((z.get('Config') or {}).get('PrivateZone')),
        'comment': (z.get('Config') or {}).get('Comment', ''),
        'resourceRecordSetCount': z.get('ResourceRecordSetCount', 0),
        'vpcIds': [v['VPCId'] for v in full.get('VPCs', [])],
    }


def compose(c):
    s = c.cloud_spec
    partition = c.setting('awsPartition') or 'aws'  # before poll: reading a setting is itself a requirement
    poll(c, 'aws', {k: s.get(k) for k in ('region', 'zoneId', 'name', 'privateZone', 'vpcId', 'tags')},
         lambda: lookup(s, partition), (BotoCoreError, ClientError), lambda out: f'{out["name"]} ({out["zoneId"]})')
