import pytest

from registry.core.keys import key_for

ARN = 'arn:aws:kms:us-east-1:111122223333:key/1234abcd-12ab-34cd-56ef-1234567890ab'
GCP = 'projects/p/locations/us-central1/keyRings/platform/cryptoKeys/data'


def test_unset_and_valid():
    assert key_for({}, 'aws', 'us-east-1') is None
    assert key_for({'encryptionKey': {'gcp': GCP}}, 'aws', 'us-east-1') is None  # the other cloud's key is ignored
    assert key_for({'encryptionKey': {'aws': ARN}}, 'aws', 'us-east-1') == ARN
    assert key_for({'encryptionKey': {'gcp': GCP}}, 'gcp', 'us-central1') == GCP
    alias = 'arn:aws:kms:us-east-1:111122223333:alias/platform-data'
    assert key_for({'encryptionKey': {'aws': alias}}, 'aws', 'us-east-1') == alias


@pytest.mark.parametrize('cloud,key,region,aliases,words', [
    ('aws', ARN, 'us-west-2', True, 'the key is in us-east-1, this resource in us-west-2'),
    ('gcp', GCP, 'europe-west1', True, 'the key is in us-central1'),
    ('aws', 'alias/platform', 'us-east-1', True, 'is not a key'),
    ('gcp', ARN, 'us-central1', True, 'is not a key'),
    ('aws', 'arn:aws:kms:us-east-1:111122223333:alias/x', 'us-east-1', False, 'not an alias')])
def test_rejected(cloud, key, region, aliases, words):
    with pytest.raises(ValueError, match=f'spec.encryptionKey.{cloud}'):
        key_for({'encryptionKey': {cloud: key}}, cloud, region, aliases)
    try:
        key_for({'encryptionKey': {cloud: key}}, cloud, region, aliases)
    except ValueError as e:
        assert words in str(e)
