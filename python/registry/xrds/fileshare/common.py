"""FileShare root fields -> cloud fields (core/common.py applies them; a cloud field the consumer set wins).

Design: docs/superpowers/specs/2026-12-12-fileshare-design.md. networkRef is read by the cloud code (it needs the lookup).
"""
import re

from registry.core.keys import key_for


def gcp_region(location: str | None) -> str | None:
    """us-central1-a -> us-central1; a region stays as it is."""
    return re.sub(r'-[a-z]$', '', location) if location else None


def entries(eff: dict) -> list[tuple]:
    if eff['provider'] == 'aws':
        key = key_for(eff, 'aws', (eff.get('aws') or {}).get('region'))
        return [('kmsKeyArn', key, 'encryptionKey.aws'), ('encrypted', True, 'encryptionKey.aws')] if key else []
    key = key_for(eff, 'gcp', gcp_region((eff.get('gcp') or {}).get('location')))
    return [('kmsKeyName', key, 'encryptionKey.gcp')] if key else []
