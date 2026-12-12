import pytest

from registry.core.deletion import management_policies
from registry.core.naming import resource_name
from registry.core.tags import merge, org_tags, reserved_used


def test_resource_name_suffix():
    assert resource_name('team-a-assets', 'logs') == 'team-a-assets-logs'


@pytest.mark.parametrize('bad', ['a' * 60 + '-policy', 'My_Bucket', 'ab', '-x-y'])
def test_resource_name_invalid(bad):
    with pytest.raises(ValueError):
        resource_name(bad)


def test_org_tags_and_reserved():
    assert reserved_used({'managed-by': 'me', 'team': 'a'}) == ['managed-by']
    assert merge({'team': 'a'}, org_tags('ns', 'x')) == {
        'team': 'a', 'managed-by': 'crossplane', 'xr-namespace': 'ns', 'xr-name': 'x'}


def test_management_policies():
    assert 'Delete' not in management_policies('Retain')
    assert management_policies('Delete') == management_policies('Force') == ['*']
    with pytest.raises(ValueError):
        management_policies('Orphan')
