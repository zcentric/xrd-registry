POLICIES = ('Delete', 'Retain', 'Force')
DEFAULT = 'Retain'


def management_policies(policy: str) -> list[str]:
    """Retain orphans the cloud resource on delete; Delete/Force let Crossplane delete it."""
    if policy == 'Retain':
        return ['Observe', 'Create', 'Update', 'LateInitialize']
    if policy in ('Delete', 'Force'):
        return ['*']
    raise ValueError(f'unknown deletionPolicy {policy!r}')
