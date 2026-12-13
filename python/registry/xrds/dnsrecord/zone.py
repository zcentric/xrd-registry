"""The zone a DnsRecord goes in, and the record's full name in it. Shared by aws.py and gcp.py."""

DEFAULT_TTL = 300  # neither module has a TTL default, and both clouds need one for plain records

# cloud -> (cloud field naming the zone explicitly, ZoneLookup status keys -> our keys)
EXPLICIT = {'aws': 'zoneId', 'gcp': 'managedZone'}
FROM_LOOKUP = {'aws': {'zoneId': 'zoneId', 'name': 'domain'},
               'gcp': {'managedZone': 'managedZone', 'dnsName': 'domain', 'project': 'project'}}


def bare(name: str | None) -> str | None:
    """example.com. / Example.COM -> example.com."""
    return name.rstrip('.').lower() if name else None


def resolve(c, cloud: str) -> dict | None:
    """{'zoneId'|'managedZone', 'domain' (no trailing dot, None if unknown), 'project'}. None while the ZoneLookup
    isn't ready (the base then keeps what exists). A field set in the cloud block wins over the lookup's."""
    s = c.cloud_spec
    found = {}
    if not s.get(EXPLICIT[cloud]):
        ref = (c.effective.get('zoneRef') or {}).get('name')
        if not ref:
            raise ValueError(f'spec.zoneRef: which zone? Set a ZoneLookup, or {cloud}.{EXPLICIT[cloud]}')
        st = c.require('ZoneLookup', ref)
        if st is None:
            return None
        z = st.get(cloud) or {}
        if not z:
            raise ValueError(f'spec.zoneRef: ZoneLookup {ref} has no {cloud} zone (spec.provider is {cloud})')
        found = {ours: z.get(theirs) for theirs, ours in FROM_LOOKUP[cloud].items()}
    explicit = {k: s.get(k) for k in (EXPLICIT[cloud], 'domain', 'project') if s.get(k)}
    out = {**found, **explicit}
    out['domain'] = bare(out.get('domain'))
    return out


def inside(name: str, domain: str) -> bool:
    n = name.lower()
    return n == domain or n.endswith('.' + domain)


def fqdn(record_name: str, domain: str | None) -> str:
    """spec.recordName -> full name without the trailing dot. "" / "@" = apex, "x." = absolute, a name ending in the
    zone's domain = as is, anything else is relative. With the domain unknown (AWS zone named only by aws.zoneId) a
    relative name is returned unchanged: the Route53 provider appends the zone's name itself."""
    n = record_name.strip()
    if n in ('', '@'):
        if not domain:
            raise ValueError('spec.recordName: the zone apex needs the zone\'s name (use spec.zoneRef, or gcp.domain)')
        return domain
    if n.endswith('.'):
        out = n[:-1]
    elif not domain:
        return n
    elif inside(n, domain):
        out = n
    else:
        out = f'{n}.{domain}'
    if domain and not inside(out, domain):
        raise ValueError(f'spec.recordName {record_name!r} is not in zone {domain}')
    return out


def relative(name: str, domain: str | None) -> str:
    """The modules' relative `name`: "" = apex (GCP module), anything else gets ".<domain>" appended."""
    if not domain:
        if not name:
            raise ValueError('the zone apex needs the zone\'s DNS name (use spec.zoneRef, or gcp.domain)')
        return name
    return f'{name}.{domain}' if name else domain
