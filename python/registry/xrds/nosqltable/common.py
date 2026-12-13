"""NoSqlTable root fields -> cloud fields (core/common.py applies them; a cloud field the consumer set wins)."""
from registry.core.keys import key_for

# Firestore multi-regions take a CMEK key from the matching KMS multi-region
GCP_KEY_LOCATION = {'nam5': 'us', 'nam7': 'us', 'eur3': 'europe'}


def entries(eff: dict) -> list[tuple]:
    pitr = eff.get('pointInTimeRecovery')
    if eff['provider'] == 'aws':
        out = [('pointInTimeRecoveryEnabled', pitr, 'pointInTimeRecovery')] if pitr is not None else []
        # DynamoDB reports the key ARN back: an alias would never converge
        key = key_for(eff, 'aws', (eff.get('aws') or {}).get('region'), aliases=False)
        if key:
            out += [('serverSideEncryptionKmsKeyArn', key, 'encryptionKey.aws'),
                    ('serverSideEncryptionEnabled', True, 'encryptionKey.aws')]
        return out
    out = [('pointInTimeRecoveryEnablement', f'POINT_IN_TIME_RECOVERY_{"ENABLED" if pitr else "DISABLED"}',
            'pointInTimeRecovery')] if pitr is not None else []
    location = (eff.get('gcp') or {}).get('location')
    key = key_for(eff, 'gcp', GCP_KEY_LOCATION.get(location, location))
    return out + ([('kmsKeyName', key, 'encryptionKey.gcp')] if key else [])
