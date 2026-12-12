import yaml
from harness import run

GUARDRAIL = 'registry.xrds.guardrail.Guardrail'
ECHO_XRD = {
    'apiVersion': 'apiextensions.crossplane.io/v2', 'kind': 'CompositeResourceDefinition',
    'metadata': {'name': 'echos.platform.zcentric.com'},
    'spec': {'group': 'platform.zcentric.com', 'names': {'kind': 'Echo', 'plural': 'echos'},
             'versions': [{'name': 'v1alpha1', 'referenceable': True, 'schema': {'openAPIV3Schema': {
                 'properties': {'spec': {'properties': {'aws': {'properties': {'region': {}, 'acl': {}}}}}}}}}]},
}


def g(**spec):
    return {'apiVersion': 'platform.zcentric.com/v1alpha1', 'kind': 'Guardrail', 'metadata': {'name': 'g'},
            'spec': {'target': {'kind': 'Echo'}, **spec}}


def test_valid_guardrail():
    out = run(g(locked={'aws': {'region': 'us-east-1'}}, forbidden={'aws.acl': ['public-read']}),
              GUARDRAIL, cluster=[ECHO_XRD])
    assert out['xr']['status']['valid'] is True


def test_unknown_path_reported():
    out = run(g(locked={'aws': {'regoin': 'us-east-1'}}), GUARDRAIL, cluster=[ECHO_XRD])
    assert out['xr']['status']['valid'] is False
    assert any('aws.regoin' in p for p in out['xr']['status']['problems'])


def test_unknown_target_reported():
    out = run(g(target={'kind': 'Nope'}), GUARDRAIL, cluster=[ECHO_XRD])
    assert out['xr']['status']['valid'] is False


def test_definition_is_cluster_scoped():
    d = yaml.safe_load(open('xrds/guardrail/definition.yaml'))
    assert d['spec']['scope'] == 'Cluster'
