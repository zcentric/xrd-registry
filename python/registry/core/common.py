"""Root fields shared by every cloud, mapped into each cloud block (AGENTS.md "Common fields").

An XRD's mapping turns the effective root fields into entries `(path, value, root)`: `path` is
relative to the cloud block (`transitEncryptionEnabled`, `valkey.engineVersion`), `root` the
root field it comes from. A cloud field the consumer set, or a Guardrail locked, wins over the
mapped value: that is the escape hatch for values the mapping doesn't know yet.
"""
from .guardrails import _MISSING, get_path, set_path


def _lock_on(locks: dict, path: str):
    """The (value, guardrail) locking `path` or anything below it, else None."""
    return next((v for p, v in locks.items() if p == path or p.startswith(path + '.')), None)


def apply(entries, provider: str, consumer: dict, cloud_spec: dict, locks: dict) -> list[str]:
    """Fill `cloud_spec` from `entries`; return Guardrail violations.

    A lock on a root field binds the cloud fields it maps to, and a lock on a cloud field binds
    the root field the consumer set: an explicit value contradicting the other side is rejected."""
    violations = []
    for path, value, root in entries:
        full = f'{provider}.{path}'
        explicit = get_path(consumer, full)
        root_lock = _lock_on(locks, root)
        if root_lock and explicit is not _MISSING and explicit != value:
            violations.append(f'spec.{full} is {explicit!r}, but spec.{root} is locked by Guardrail {root_lock[1]} '
                              f'(maps to {value!r})')
        if full in locks and get_path(consumer, root) is not _MISSING and locks[full][0] != value:
            violations.append(f'spec.{root} maps spec.{full} to {value!r}, but it is locked to {locks[full][0]!r} '
                              f'by Guardrail {locks[full][1]}')
        if explicit is _MISSING and full not in locks:
            set_path(cloud_spec, path, value)
    return violations
