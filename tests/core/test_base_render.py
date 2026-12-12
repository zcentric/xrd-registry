from harness import fatal, run

ECHO = 'fixture_xrds.echo.Echo'
API = 'platform.zcentric.com/v1alpha1'


def xr(**spec):
    return {'apiVersion': API, 'kind': 'Echo', 'metadata': {'name': 'assets', 'namespace': 'team-a'},
            'spec': {'name': 'team-a-assets', 'provider': 'aws', 'aws': {'region': 'us-east-1'}, **spec}}


NS = {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': 'team-a', 'labels': {'env': 'prod'}}}


def guardrail(name, **spec):
    return {'apiVersion': API, 'kind': 'Guardrail', 'metadata': {'name': name},
            'spec': {'target': {'kind': 'Echo'}, **spec}}


def test_composes_with_org_tags_and_provider_config():
    out = run(xr(tags={'team': 'a'}), ECHO, cluster=[NS])
    assert not fatal(out)
    b = out['resources']['bucket']
    assert b['spec']['forProvider']['tags'] == {
        'team': 'a', 'managed-by': 'crossplane', 'xr-namespace': 'team-a', 'xr-name': 'assets'}
    assert b['spec']['providerConfigRef'] == {'kind': 'ClusterProviderConfig', 'name': 'default'}


def test_reserved_tag_rejected():
    out = run(xr(tags={'managed-by': 'me'}), ECHO, cluster=[NS])
    assert fatal(out) and 'managed-by' in fatal(out)[0]
    assert out['resources'] == {}


def test_retain_is_default_policy():
    out = run(xr(), ECHO, cluster=[NS])
    assert 'Delete' not in out['resources']['bucket']['spec']['managementPolicies']


def test_switch_retain_to_force_updates_mr():
    observed = {'bucket': run(xr(), ECHO, cluster=[NS])['resources']['bucket']}
    out = run(xr(deletionPolicy='Force'), ECHO, observed=observed, cluster=[NS])
    assert out['resources']['bucket']['spec']['managementPolicies'] == ['*']


def test_guardrails_requested_with_select_all():
    out = run(xr(), ECHO, cluster=[NS])
    assert out['requirements']['guardrails']['matchLabels'] == {}


def test_locked_value_reaches_mr():
    g = guardrail('lock', locked={'aws': {'objectLockEnabled': True}})
    out = run(xr(), ECHO, cluster=[NS, g])
    assert not fatal(out)
    assert out['resources']['bucket']['spec']['forProvider']['objectLockEnabled'] is True
    assert out['xr']['status']['guardrails']['applied'] == ['lock']


def test_violation_is_fatal_and_composes_nothing():
    g = guardrail('lock', locked={'aws': {'region': 'eu-west-1'}})
    out = run(xr(), ECHO, cluster=[NS, g])
    assert fatal(out) and 'spec.aws.region is locked' in fatal(out)[0]
    assert out['resources'] == {}


def test_namespace_selector_uses_namespace_labels():
    g = guardrail('dev-only', namespaceSelector={'matchLabels': {'env': 'dev'}}, locked={'aws': {'region': 'eu-west-1'}})
    assert not fatal(run(xr(), ECHO, cluster=[NS, g]))


def test_unsupported_provider():
    out = run(xr(provider='gcp'), ECHO, cluster=[NS])
    assert fatal(out) and 'gcp' in fatal(out)[0]


def test_later_reconcile_completes_with_zero_guardrails():
    # Crossplane sends last reconcile's (empty) Guardrail result up front; compose must still finish.
    first = run(xr(), ECHO, cluster=[NS])
    observed = {'bucket': {**first['resources']['bucket'],
                           'status': {'conditions': [{'type': 'Ready', 'status': 'True', 'reason': 'Available'}]}}}
    again = run(xr(), ECHO, observed=observed, cluster=[NS], bootstrap=first['requirements'])
    assert again['passes'] == 1
    assert 'AllComposed' in [c.get('reason') for c in again['conditions']]
    assert again['ready']['bucket'] == 'READY_TRUE'
