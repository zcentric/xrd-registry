"""Queue root fields -> cloud fields (core/common.py applies them; a cloud field the consumer set wins).

AWS: one SQS queue (+ dead-letter queue). GCP: a topic plus the default pull subscription named spec.name
(spec.gcp.subscription), which is what the root fields describe. Values a cloud can't honour raise ValueError.
"""
from registry.core.keys import key_for


def _check(eff: dict, field: str, lo: int, hi: int, cloud: str):
    value = eff.get(field)
    if value is not None and not lo <= value <= hi:
        raise ValueError(f'spec.{field} {value}: {cloud} allows {lo}-{hi}')
    return value


def _aws(eff: dict) -> list[tuple]:
    out = []
    if eff.get('fifo') is not None:
        out.append(('fifoQueue', eff['fifo'], 'fifo'))
    for field in ('visibilityTimeoutSeconds', 'messageRetentionSeconds'):
        if eff.get(field) is not None:
            out.append((field, eff[field], field))
    if eff.get('deadLetterQueue') is not None:
        out.append(('createDlq', eff['deadLetterQueue'], 'deadLetterQueue'))
    if eff.get('maxReceiveCount') is not None:
        out.append(('redrivePolicy.maxReceiveCount', eff['maxReceiveCount'], 'maxReceiveCount'))
    key = key_for(eff, 'aws', (eff.get('aws') or {}).get('region'))
    if key:
        out.append(('kmsMasterKeyId', key, 'encryptionKey.aws'))
    return out


def _gcp(eff: dict) -> list[tuple]:
    out = []
    if eff.get('fifo') is not None:
        out += [('subscription.enableMessageOrdering', eff['fifo'], 'fifo'),
                ('subscription.enableExactlyOnceDelivery', eff['fifo'], 'fifo')]
    if (v := _check(eff, 'visibilityTimeoutSeconds', 10, 600, 'GCP (ack deadline)')) is not None:
        out.append(('subscription.ackDeadlineSeconds', v, 'visibilityTimeoutSeconds'))
    if (v := _check(eff, 'messageRetentionSeconds', 600, 604800, 'GCP')) is not None:
        out.append(('subscription.messageRetentionDuration', f'{v}s', 'messageRetentionSeconds'))
    if eff.get('deadLetterQueue') is not None:
        out.append(('createDeadLetterTopic', eff['deadLetterQueue'], 'deadLetterQueue'))
    if (v := _check(eff, 'maxReceiveCount', 5, 100, 'GCP (max delivery attempts)')) is not None:
        out.append(('subscription.maxDeliveryAttempts', v, 'maxReceiveCount'))
    # Pub/Sub topics are global: the key's location isn't tied to a region the XR names
    key = key_for(eff, 'gcp', None)
    if key:
        out.append(('topicKmsKeyName', key, 'encryptionKey.gcp'))
    return out


def entries(eff: dict) -> list[tuple]:
    cloud = eff.get(eff['provider']) or {}
    dlq = eff.get('deadLetterQueue') or cloud.get('createDlq') or cloud.get('createDeadLetterTopic')
    if eff.get('maxReceiveCount') is not None and not dlq:
        raise ValueError('spec.maxReceiveCount needs spec.deadLetterQueue: true')
    return {'aws': _aws, 'gcp': _gcp}[eff['provider']](eff)
