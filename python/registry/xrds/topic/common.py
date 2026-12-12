"""Topic root fields -> cloud fields (core/common.py applies them; a cloud field the consumer set wins)."""
from registry.core.keys import key_for


def entries(eff: dict) -> list[tuple]:
    if eff['provider'] == 'aws':
        key = key_for(eff, 'aws', (eff.get('aws') or {}).get('region'))
        return [('kmsMasterKeyId', key, 'encryptionKey.aws')] if key else []
    # Pub/Sub topics are global: the key's location isn't tied to a region the XR names
    key = key_for(eff, 'gcp', None)
    return [('topicKmsKeyName', key, 'encryptionKey.gcp')] if key else []
