"""Registry root fields -> cloud fields (core/common.py applies them; a cloud field the consumer set wins)."""
from registry.core.keys import key_for


def entries(eff: dict) -> list[tuple]:
    cloud = eff.get(eff['provider']) or {}
    immutable = eff.get('immutableTags')
    out = []
    if eff['provider'] == 'aws':
        if key := key_for(eff, 'aws', cloud.get('region')):
            out += [('repositoryEncryptionType', 'KMS', 'encryptionKey.aws'), ('repositoryKmsKey', key, 'encryptionKey.aws')]
        if immutable is not None:
            out.append(('repositoryImageTagMutability', 'IMMUTABLE' if immutable else 'MUTABLE', 'immutableTags'))
        return out
    if key := key_for(eff, 'gcp', cloud.get('location')):
        out.append(('kmsKeyName', key, 'encryptionKey.gcp'))
    if immutable is not None:
        if (cloud.get('format') or 'DOCKER') != 'DOCKER':
            raise ValueError(f'spec.immutableTags: tags exist only in DOCKER repositories (gcp.format is {cloud["format"]})')
        out.append(('dockerConfig.immutableTags', bool(immutable), 'immutableTags'))
    return out
