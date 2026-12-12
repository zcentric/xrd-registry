"""Root fields mapped into cloud blocks (registry.core.common)."""
from registry.core.common import apply

ENTRIES = [('transitEncryptionEnabled', True, 'transitEncryption'),
           ('redisConfigs.maxmemory-policy', 'allkeys-lru', 'parameters.maxmemory-policy')]


def test_fills_unset_cloud_fields():
    cloud = {'region': 'us-east-1'}
    assert apply(ENTRIES, 'aws', {'aws': cloud}, cloud, {}) == []
    assert cloud == {'region': 'us-east-1', 'transitEncryptionEnabled': True,
                     'redisConfigs': {'maxmemory-policy': 'allkeys-lru'}}


def test_explicit_cloud_field_wins():
    consumer = {'transitEncryption': True, 'aws': {'transitEncryptionEnabled': False}}
    cloud = dict(consumer['aws'])
    assert apply(ENTRIES, 'aws', consumer, cloud, {}) == []
    assert cloud['transitEncryptionEnabled'] is False


def test_root_lock_binds_cloud_override():
    consumer = {'aws': {'transitEncryptionEnabled': False}}
    bad = apply(ENTRIES, 'aws', consumer, dict(consumer['aws']), {'transitEncryption': (True, 'baseline')})
    assert bad == ["spec.aws.transitEncryptionEnabled is False, but spec.transitEncryption is locked by "
                   "Guardrail baseline (maps to True)"]
    # same value as the lock maps to: fine
    consumer = {'aws': {'transitEncryptionEnabled': True}}
    assert apply(ENTRIES, 'aws', consumer, dict(consumer['aws']), {'transitEncryption': (True, 'baseline')}) == []


def test_lock_on_a_map_key_binds_that_key_only():
    consumer = {'aws': {'redisConfigs': {'maxmemory-policy': 'noeviction'}}}
    locks = {'parameters.maxmemory-policy': ('allkeys-lru', 'mem')}
    assert 'spec.parameters.maxmemory-policy is locked' in apply(ENTRIES, 'aws', consumer, {}, locks)[0]


def test_cloud_lock_binds_consumer_root_value():
    entries = [('transitEncryptionEnabled', False, 'transitEncryption')]
    locks = {'aws.transitEncryptionEnabled': (True, 'baseline')}
    cloud = {'transitEncryptionEnabled': True}  # filled by the lock
    bad = apply(entries, 'aws', {'transitEncryption': False}, cloud, locks)
    assert bad == ["spec.transitEncryption maps spec.aws.transitEncryptionEnabled to False, but it is locked to True "
                   "by Guardrail baseline"]
    # the root value came from a Guardrail default, not the consumer: the lock just wins
    assert apply(entries, 'aws', {}, cloud, locks) == [] and cloud['transitEncryptionEnabled'] is True
