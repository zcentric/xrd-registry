"""AWS NetworkLookup: find exactly one VPC and publish what terraform-aws-modules/vpc would output.

Data source: composes nothing. Queries EC2 (plus ElastiCache/RDS subnet groups) from the function,
at most once per CHECK_INTERVAL for an unchanged spec.
"""
import datetime
import json
import re

from botocore.exceptions import BotoCoreError, ClientError

CHECK_INTERVAL = 300  # seconds
TIERS = {'public': 'public', 'private': 'private', 'database': 'db', 'elasticache': 'elasticache',
         'intra': 'intra', 'redshift': 'redshift', 'outpost': 'outpost'}  # vpc module *_subnet_suffix defaults


class NotExactlyOne(Exception):
    pass


def _client(service: str, region: str):
    """boto3 client; credentials/endpoint from the function pod (IRSA, or AWS_ENDPOINT_URL locally)."""
    import boto3
    return boto3.client(service, region_name=region)


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def _all(client, op: str, key: str, **kw) -> list:
    return [x for page in client.get_paginator(op).paginate(**kw) for x in page[key]]


def _name(tags) -> str:
    return next((t['Value'] for t in tags or [] if t['Key'] == 'Name'), '')


def lookup(s: dict, partition: str) -> dict:
    region = s['region']
    ec2 = _client('ec2', region)
    kw = {}
    if s.get('vpcId'):
        kw['VpcIds'] = [s['vpcId']]
    if s.get('vpcTags'):
        kw['Filters'] = [{'Name': f'tag:{k}', 'Values': [v]} for k, v in sorted(s['vpcTags'].items())]
    vpcs = _all(ec2, 'describe_vpcs', 'Vpcs', **kw)
    if len(vpcs) != 1:
        what = ', '.join(([f'id {s["vpcId"]}'] if s.get('vpcId') else []) +
                         ([f'tags {s["vpcTags"]}'] if s.get('vpcTags') else []))
        raise NotExactlyOne(f'{len(vpcs)} VPCs match {what} in {region}; need exactly one')
    vpc = vpcs[0]
    vid, owner = vpc['VpcId'], vpc['OwnerId']
    by_vpc = [{'Name': 'vpc-id', 'Values': [vid]}]

    subnets = sorted(_all(ec2, 'describe_subnets', 'Subnets', Filters=by_vpc),
                     key=lambda x: (x['AvailabilityZone'], x['CidrBlock']))
    tables = _all(ec2, 'describe_route_tables', 'RouteTables', Filters=by_vpc)
    main_rt = next((t['RouteTableId'] for t in tables for a in t.get('Associations', []) if a.get('Main')), '')
    rt_of = {a['SubnetId']: t['RouteTableId'] for t in tables for a in t.get('Associations', []) if a.get('SubnetId')}
    igws = _all(ec2, 'describe_internet_gateways', 'InternetGateways',
                Filters=[{'Name': 'attachment.vpc-id', 'Values': [vid]}])
    nats = _all(ec2, 'describe_nat_gateways', 'NatGateways',
                Filter=by_vpc + [{'Name': 'state', 'Values': ['available']}])
    default_sg = _all(ec2, 'describe_security_groups', 'SecurityGroups',
                      Filters=by_vpc + [{'Name': 'group-name', 'Values': ['default']}])
    default_acl = _all(ec2, 'describe_network_acls', 'NetworkAcls',
                       Filters=by_vpc + [{'Name': 'default', 'Values': ['true']}])
    dns = {a: ec2.describe_vpc_attribute(VpcId=vid, Attribute=a)[a[0].upper() + a[1:]]['Value']
           for a in ('enableDnsSupport', 'enableDnsHostnames')}

    out = {
        'vpcId': vid,
        'vpcArn': f'arn:{partition}:ec2:{region}:{owner}:vpc/{vid}',
        'vpcCidrBlock': vpc['CidrBlock'],
        'vpcSecondaryCidrBlocks': [a['CidrBlock'] for a in vpc.get('CidrBlockAssociationSet', [])
                                   if a['CidrBlock'] != vpc['CidrBlock']
                                   and a.get('CidrBlockState', {}).get('State') == 'associated'],
        'vpcIpv6CidrBlock': next((a['Ipv6CidrBlock'] for a in vpc.get('Ipv6CidrBlockAssociationSet', [])
                                  if a.get('Ipv6CidrBlockState', {}).get('State') == 'associated'), ''),
        'vpcOwnerId': owner,
        'vpcInstanceTenancy': vpc.get('InstanceTenancy', ''),
        'vpcEnableDnsSupport': dns['enableDnsSupport'],
        'vpcEnableDnsHostnames': dns['enableDnsHostnames'],
        'vpcMainRouteTableId': main_rt,
        'defaultRouteTableId': main_rt,
        'defaultSecurityGroupId': default_sg[0]['GroupId'] if default_sg else '',
        'defaultNetworkAclId': default_acl[0]['NetworkAclId'] if default_acl else '',
        'azs': sorted({x['AvailabilityZone'] for x in subnets}),
        'igwId': igws[0]['InternetGatewayId'] if igws else '',
        'igwArn': f'arn:{partition}:ec2:{region}:{owner}:internet-gateway/{igws[0]["InternetGatewayId"]}' if igws else '',
        'natgwIds': [n['NatGatewayId'] for n in nats],
        'natPublicIps': [a['PublicIp'] for n in nats for a in n.get('NatGatewayAddresses', []) if a.get('PublicIp')],
        'subnets': [x['SubnetId'] for x in subnets],
    }

    suffixes = {**TIERS, **(s.get('subnetSuffixes') or {})}
    tier_of = {}
    for x in subnets:
        name = _name(x.get('Tags'))
        tier_of[x['SubnetId']] = next((t for t, suf in suffixes.items() if re.search(f'-{re.escape(suf)}-', name)), None)
    for tier in TIERS:
        mine = [x for x in subnets if tier_of[x['SubnetId']] == tier]
        out[f'{tier}Subnets'] = [x['SubnetId'] for x in mine]
        out[f'{tier}SubnetArns'] = [x.get('SubnetArn') or
                                    f'arn:{partition}:ec2:{region}:{owner}:subnet/{x["SubnetId"]}' for x in mine]
        out[f'{tier}SubnetsCidrBlocks'] = [x['CidrBlock'] for x in mine]
        out[f'{tier}SubnetsIpv6CidrBlocks'] = [a['Ipv6CidrBlock'] for x in mine
                                               for a in x.get('Ipv6CidrBlockAssociationSet', [])]
        out[f'{tier}RouteTableIds'] = list(dict.fromkeys(rt_of.get(x['SubnetId'], main_rt) for x in mine))

    # Subnet groups the vpc module makes (create_*_subnet_group): the group whose subnets are exactly the tier's.
    def group_for(subnet_ids, groups, name_key, members):
        want = set(subnet_ids)
        hits = [g[name_key] for g in groups if g.get('VpcId') == vid and want and set(members(g)) == want]
        return hits[0] if len(hits) == 1 else ''

    out['elasticacheSubnetGroupName'] = group_for(
        out['elasticacheSubnets'], _all(_client('elasticache', region), 'describe_cache_subnet_groups', 'CacheSubnetGroups'),
        'CacheSubnetGroupName', lambda g: [x['SubnetIdentifier'] for x in g.get('Subnets', [])])
    out['databaseSubnetGroupName'] = group_for(
        out['databaseSubnets'], _all(_client('rds', region), 'describe_db_subnet_groups', 'DBSubnetGroups'),
        'DBSubnetGroupName', lambda g: [x['SubnetIdentifier'] for x in g.get('Subnets', [])])
    return out


def _publish(c, status: dict):
    for key in ('found', 'message', 'lastChecked', 'query', 'aws'):
        if key in status:
            c.status[key] = status[key]
    c.ready = bool(status.get('found'))


def compose(c):
    s = c.cloud_spec
    query = json.dumps({k: s.get(k) for k in ('region', 'vpcId', 'vpcTags', 'subnetSuffixes')}, sort_keys=True)
    prev = c.observed_status
    now = _now()
    try:
        last = datetime.datetime.fromisoformat(prev['lastChecked'])
    except (KeyError, TypeError, ValueError):
        last = None
    if prev.get('query') == query and last and (now - last).total_seconds() < CHECK_INTERVAL:
        return _publish(c, prev)  # rate-limited: republish every field unchanged

    partition = c.setting('awsPartition') or 'aws'
    if c.requirements_pending:
        return  # Crossplane calls again with them; don't query AWS for a pass that is thrown away
    stamp = now.isoformat(timespec='seconds').replace('+00:00', 'Z')
    try:
        aws = lookup(s, partition)
    except NotExactlyOne as e:
        return _publish(c, {'found': False, 'message': str(e), 'lastChecked': stamp, 'query': query, 'aws': {}})
    except (BotoCoreError, ClientError) as e:
        if prev.get('query') == query and prev.get('found'):
            # transient AWS error: keep serving the last good result; lastChecked unchanged so we retry
            return _publish(c, {**prev, 'message': f'lookup failed, keeping result from {prev["lastChecked"]}: {e}'})
        return _publish(c, {'found': False, 'message': f'lookup failed: {e}', 'query': query, 'aws': {}})
    _publish(c, {'found': True, 'message': f'Found {aws["vpcId"]}', 'lastChecked': stamp, 'query': query, 'aws': aws})
