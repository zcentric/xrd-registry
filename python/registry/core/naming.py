import re

NAME_PATTERN = r'^[a-z0-9]([a-z0-9-]{1,61}[a-z0-9])$'


def resource_name(base: str, suffix: str = '') -> str:
    """`base` or `base-suffix`; must stay a valid 3-63 char DNS label (also a valid S3 name)."""
    name = f'{base}-{suffix}' if suffix else base
    if not re.fullmatch(NAME_PATTERN, name):
        raise ValueError(f'invalid resource name {name!r}: lowercase letters, digits, "-", 3-63 chars')
    return name
