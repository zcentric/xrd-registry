"""Generated database passwords, kept in a composed Secret `database-<xr>-credentials` in the XR's namespace.

Design (user decision: the password always reaches the app's Secret): passwords are generated once and kept from the
observed Secret on every later reconcile; MRs read them through passwordSecretRef-style references. Nothing secret is
ever in the XR spec or status.
"""
import base64
import secrets
import string

from registry.core.base import plain

RESOURCE = 'credentials'
SPECIAL = '!#$%*()-_=+[]{}<>:?'  # random_password's default set minus characters RDS forbids ('/', '@', '"', ' ')


def generate(special: bool = False, length: int = 32) -> str:
    """Like the modules' random_password: at least one lower, upper and digit (and special when asked)."""
    pools = [string.ascii_lowercase, string.ascii_uppercase, string.digits] + ([SPECIAL] if special else [])
    alphabet = ''.join(pools)
    while True:
        pw = ''.join(secrets.choice(alphabet) for _ in range(length))
        if all(any(ch in pool for ch in pw) for pool in pools):
            return pw


class Credentials:
    """Passwords by key ('password', 'user-<name>'). `ready` is False until the Secret has been created: MRs that
    read it wait (a live MR is never dropped; see compose callers)."""

    def __init__(self, c):
        self.c = c
        self.name = f'database-{c.xr_name}-credentials'
        observed = plain(c.request.observed.resources[RESOURCE].resource) if RESOURCE in c.request.observed.resources else None
        data = (observed or {}).get('data') or {}
        self.values = {k: base64.b64decode(str(v)).decode() for k, v in data.items()}
        self.ready = bool(self.values)
        self.wanted: dict[str, str] = {}

    def want(self, key: str, special: bool = False) -> str:
        """The password stored under `key`, generated the first time it is wanted."""
        if key not in self.values:
            self.values[key] = generate(special)
        self.wanted[key] = self.values[key]
        return self.values[key]

    def ref(self, key: str) -> dict:
        return {'name': self.name, 'key': key}

    def compose(self):
        """Desire the Secret with every wanted password (call last)."""
        if self.wanted:
            self.c.resources[RESOURCE] = {
                'apiVersion': 'v1', 'kind': 'Secret', 'type': 'Opaque', 'metadata': {'name': self.name},
                'data': {k: base64.b64encode(v.encode()).decode() for k, v in sorted(self.wanted.items())}}
