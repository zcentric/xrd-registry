"""DnsRecord root fields -> cloud fields (core/common.py applies them; a cloud field the consumer set wins).

recordName and zoneRef are not mapped here: both need the zone, which the cloud code reads from the ZoneLookup
(zone.py).
"""


def entries(eff: dict) -> list[tuple]:
    return [(field, eff[field], field) for field in ('type', 'ttl', 'records') if eff.get(field) is not None]
