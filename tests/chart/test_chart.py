import subprocess

import yaml


def template(*sets):
    subprocess.run(['bash', 'hack/chart-sync.sh'], check=True)
    args = ['helm', 'template', 't', 'charts/xrd-registry', '-n', 'crossplane-system']
    for s in sets:
        args += ['--set', s]
    return [d for d in yaml.safe_load_all(subprocess.run(args, check=True, capture_output=True, text=True).stdout) if d]


def test_python_packages_as_configmaps():
    cms = {d['metadata']['labels']['function-pythonic.package']: d['data']
           for d in template() if d['kind'] == 'ConfigMap' and d['metadata'].get('labels')}
    assert 'base.py' in cms['registry.core'] and 'guardrails.py' in cms['registry.core']
    assert '__init__.py' in cms['registry.xrds.guardrail']
    assert not any('fixture' in k for k in cms)


def test_xrd_toggle():
    names = lambda docs: {d['metadata']['name'] for d in docs if d['kind'] == 'CompositeResourceDefinition'}
    assert 'guardrails.platform.zcentric.com' in names(template())
    assert 'guardrails.platform.zcentric.com' not in names(template('xrds.guardrail.enabled=false'))


def test_function_runtime_config_enables_packages():
    drc = next(d for d in template() if d['kind'] == 'DeploymentRuntimeConfig')
    args = drc['spec']['deploymentTemplate']['spec']['template']['spec']['containers'][0]['args']
    assert '--packages-configmaps' in args


def test_settings_and_namespace_read():
    docs = template('aws.accountId=000000000000')
    cm = next(d for d in docs if d['kind'] == 'ConfigMap' and d['metadata']['name'] == 'xrd-registry-settings')
    assert cm['data'] == {'awsAccountId': '000000000000', 'awsPartition': 'aws', 'gcpProject': '',
                          'gcpProjectNumber': ''}
    role = next(d for d in docs if d['kind'] == 'ClusterRole')
    assert role['metadata']['labels']['rbac.crossplane.io/aggregate-to-crossplane'] == 'true'
