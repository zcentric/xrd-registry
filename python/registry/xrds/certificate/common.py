"""Certificate root fields -> cloud fields (core/common.py applies them; a cloud field the consumer set wins)."""

CLOUD_METHODS = {'aws': ('DNS', 'EMAIL'), 'gcp': ('DNS', 'LOAD_BALANCER')}


def entries(eff: dict) -> list[tuple]:
    cloud = eff['provider']
    domain, sans, method, zone = (eff.get(k) for k in ('domainName', 'subjectAlternativeNames', 'validationMethod', 'dnsZone'))
    if method and method not in CLOUD_METHODS[cloud]:
        raise ValueError(f'spec.validationMethod {method}: {cloud} validates by {" or ".join(CLOUD_METHODS[cloud])}')
    if cloud == 'aws':
        out = [('domainName', domain, 'domainName')]
        out += [('subjectAlternativeNames', sans, 'subjectAlternativeNames')] if sans is not None else []
        out += [('validationMethod', method, 'validationMethod')] if method else []
        out += [('zoneId', zone, 'dnsZone')] if zone else []
        return out
    out = [('domains', [domain, *(sans or [])], 'domainName')]
    out += [('validationMethod', method, 'validationMethod')] if method else []
    out += [('managedZone', zone, 'dnsZone')] if zone else []
    return out
