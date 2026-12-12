"""Bucket root fields -> aws fields (core/common.py applies them; a field the consumer set wins)."""
from registry.core.keys import key_for

SSE = 'serverSideEncryptionConfiguration.rule.applyServerSideEncryptionByDefault'


def entries(eff: dict) -> list[tuple]:
    key = key_for(eff, 'aws', (eff.get('aws') or {}).get('region'))
    if not key:
        return []
    return [(f'{SSE}.sseAlgorithm', 'aws:kms', 'encryptionKey.aws'),
            (f'{SSE}.kmsMasterKeyId', key, 'encryptionKey.aws')]
