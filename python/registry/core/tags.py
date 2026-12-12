RESERVED = ('managed-by', 'xr-namespace', 'xr-name')


def org_tags(namespace: str, name: str) -> dict[str, str]:
    return {'managed-by': 'crossplane', 'xr-namespace': namespace, 'xr-name': name}


def reserved_used(user: dict) -> list[str]:
    return sorted(k for k in (user or {}) if k in RESERVED)


def merge(user: dict, org: dict) -> dict[str, str]:
    return {**(user or {}), **org}
