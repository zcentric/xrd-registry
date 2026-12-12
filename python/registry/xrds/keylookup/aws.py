"""AWS KeyLookup: find exactly one customer-managed KMS key, by alias, key id/ARN and/or tags.

Data source: composes nothing. Queries KMS from the function, at most once per CHECK_INTERVAL for an
unchanged spec (the shared loop in networklookup/poll.py). Only an enabled, customer-managed, symmetric
encrypt/decrypt key counts as found: anything else is reported, never used.
"""
from botocore.exceptions import BotoCoreError, ClientError

from registry.xrds.networklookup.poll import NotExactlyOne, poll


def _client(service: str, region: str):
    """boto3 client; credentials/endpoint from the function pod (IRSA, or AWS_ENDPOINT_URL locally)."""
    import boto3
    return boto3.client(service, region_name=region)


def _describe(kms, key_id: str) -> dict | None:
    try:
        return kms.describe_key(KeyId=key_id)['KeyMetadata']
    except ClientError as e:
        if e.response.get('Error', {}).get('Code') == 'NotFoundException':
            return None
        raise


def _tags(kms, key_id: str) -> dict:
    pages = kms.get_paginator('list_resource_tags').paginate(KeyId=key_id)
    return {t['TagKey']: t['TagValue'] for page in pages for t in page.get('Tags', [])}


def lookup(s: dict) -> dict:
    region = s['region']
    kms = _client('kms', region)
    alias = s.get('alias')
    if alias and not alias.startswith('alias/'):
        alias = f'alias/{alias}'
    what = ', '.join(f'{label} {value}' for label, value in
                     (('alias', alias), ('key', s.get('keyId')), ('tags', s.get('tags'))) if value)
    refs = [r for r in (s.get('keyId'), alias) if r]
    if refs:
        metas = [_describe(kms, r) for r in refs]
        # either one missing, or keyId and alias naming different keys: no match
        metas = [] if None in metas or len({m['KeyId'] for m in metas}) > 1 else metas[:1]
    else:
        ids = [k['KeyId'] for page in kms.get_paginator('list_keys').paginate() for k in page['Keys']]
        metas = [m for m in (_describe(kms, i) for i in ids) if m and m.get('KeyManager') == 'CUSTOMER']
    if s.get('tags'):
        metas = [m for m in metas if all(_tags(kms, m['KeyId']).get(k) == v for k, v in s['tags'].items())]
    if len(metas) != 1:
        raise NotExactlyOne(f'{len(metas)} keys match {what} in {region}; need exactly one')
    m = metas[0]
    problems = [p for p, bad in (
        ('it is AWS-managed, not customer-managed', m.get('KeyManager') != 'CUSTOMER'),
        (f'its state is {m.get("KeyState")}', m.get('KeyState') != 'Enabled'),
        (f'its usage is {m.get("KeyUsage")}', m.get('KeyUsage', 'ENCRYPT_DECRYPT') != 'ENCRYPT_DECRYPT'),
        (f'it is {m.get("KeySpec")}, not symmetric', m.get('KeySpec', 'SYMMETRIC_DEFAULT') != 'SYMMETRIC_DEFAULT'))
        if bad]
    if problems:
        raise NotExactlyOne(f'key {m["Arn"]} can\'t encrypt data at rest: {"; ".join(problems)}')
    aliases = [a for page in kms.get_paginator('list_aliases').paginate(KeyId=m['KeyId']) for a in page['Aliases']]
    named = next((a for a in aliases if a['AliasName'] == alias), aliases[0] if aliases else {})
    return {'keyArn': m['Arn'], 'keyId': m['KeyId'], 'aliasName': named.get('AliasName', ''),
            'aliasArn': named.get('AliasArn', ''), 'keyState': m['KeyState'],
            'multiRegion': bool(m.get('MultiRegion')), 'region': region}


def compose(c):
    s = c.cloud_spec
    poll(c, 'aws', {k: s.get(k) for k in ('region', 'alias', 'keyId', 'tags')},
         lambda: lookup(s), (BotoCoreError, ClientError), lambda out: out['aliasName'] or out['keyArn'])
