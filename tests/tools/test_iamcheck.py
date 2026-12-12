import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location('iamcheck', Path('hack/iamcheck.py'))
iamcheck = importlib.util.module_from_spec(spec)
spec.loader.exec_module(iamcheck)

# A two-action slice of the AWS reference, shaped like servicereference.us-east-1.amazonaws.com.
SVC = {'cache': {
    'actions': {
        'CreateGroup': {'Name': 'CreateGroup', 'ActionConditionKeys': ['aws:RequestTag/${TagKey}'],
                        'Resources': [{'Name': 'group'}, {'Name': 'subnet'}]},
        'DeleteGroup': {'Name': 'DeleteGroup', 'Resources': [{'Name': 'group'}]},
    },
    'resources': {
        'group': {'ARNFormats': ['arn:${Partition}:cache:${Region}:${Account}:group:${Id}'],
                  'ConditionKeys': ['aws:ResourceTag/${TagKey}']},
        'subnet': {'ARNFormats': ['arn:${Partition}:cache:${Region}:${Account}:subnet:${Id}']},
    }}}


def check(action, resource, condition=None):
    return iamcheck.check_statement({'Sid': 's', 'Action': action, 'Resource': resource, 'Condition': condition}, SVC)


def test_supported_tag_conditions_pass():
    assert check('cache:DeleteGroup', 'arn:aws:cache:*:*:group:*', {'StringEquals': {'aws:ResourceTag/managed-by': 'x'}}) == []
    assert check('cache:CreateGroup', '*', {'StringEquals': {'aws:RequestTag/managed-by': 'x'}}) == []


def test_unsupported_condition_is_reported():
    # DeleteGroup has no request tags: an Allow conditioned on them would never allow.
    assert check('cache:DeleteGroup', '*', {'StringEquals': {'aws:RequestTag/managed-by': 'x'}}) == [
        "s: cache:DeleteGroup does not support aws:RequestTag/${TagKey} on ['group']"]


def test_resource_type_narrows_supported_keys():
    # ResourceTag exists on group but not on subnet: scoping the grant to subnets makes it useless.
    out = check('cache:CreateGroup', 'arn:aws:cache:*:*:subnet:*', {'StringEquals': {'aws:ResourceTag/managed-by': 'x'}})
    assert out == ["s: cache:CreateGroup does not support aws:ResourceTag/${TagKey} on ['subnet']"]


def test_unknown_action_and_wrong_resource():
    assert check('cache:Nope*', '*') == ['s: cache:Nope* matches no action']
    assert check('cache:DeleteGroup', 'arn:aws:cache:*:*:subnet:*') == [
        "s: cache:DeleteGroup acts on ['group'], none of them in Resource"]
