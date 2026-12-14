"""Every registry XRD follows AGENTS.md. Runs for each xrds/<name>/ (not _template)."""
import json
from pathlib import Path

import pytest
import yaml

from registry.core.guardrails import validate

XRDS = sorted(p for p in Path('xrds').iterdir() if p.is_dir() and not p.name.startswith('_'))
DATA_XRDS = [p for p in XRDS if p.name.endswith('lookup')]
RESOURCE_XRDS = [p for p in XRDS if p.name != 'guardrail' and p not in DATA_XRDS]
DOCS = ('README.md', 'IAM.md', 'USAGE.md', 'TROUBLESHOOTING.md')


def spec_schema(xrd_dir):
    d = yaml.safe_load((xrd_dir / 'definition.yaml').read_text())
    v = next(v for v in d['spec']['versions'] if v.get('referenceable'))
    return d, v['schema']['openAPIV3Schema']['properties']['spec']


def schema_has(schema, path):
    node = schema
    for part in path.split('.'):
        props = node.get('properties') or {}
        if part in props:
            node = props[part]
        elif node.get('x-kubernetes-preserve-unknown-fields') or isinstance(node.get('additionalProperties'), dict):
            return True
        else:
            return False
    return True


@pytest.mark.parametrize('xrd', XRDS, ids=lambda p: p.name)
def test_docs_present(xrd):
    for doc in DOCS:
        assert (xrd / doc).is_file() and (xrd / doc).read_text().strip(), f'{xrd.name}/{doc} missing or empty'
    assert '__KIND__' not in ''.join((xrd / d).read_text() for d in DOCS), 'template placeholders left'


@pytest.mark.parametrize('xrd', XRDS, ids=lambda p: p.name)
def test_composition_points_at_class(xrd):
    d, _ = spec_schema(xrd)
    comp = yaml.safe_load((xrd / 'composition.yaml').read_text())
    steps = comp['spec']['pipeline']
    assert len(steps) == 1 and steps[0]['functionRef']['name'] == 'function-pythonic'
    composite = steps[0]['input']['composite']
    assert '\n' not in composite, 'no inline Python in compositions'
    assert composite == f"registry.xrds.{xrd.name}.{d['spec']['names']['kind']}"


@pytest.mark.parametrize('xrd', RESOURCE_XRDS, ids=lambda p: p.name)
def test_shared_fields(xrd):
    d, schema = spec_schema(xrd)
    assert d['apiVersion'] == 'apiextensions.crossplane.io/v2' and d['spec']['scope'] == 'Namespaced'
    assert d['spec']['group'] == 'platform.zcentric.com'
    props = schema['properties']
    assert {'name', 'provider'} <= set(schema['required'])
    assert props['name']['pattern'] == '^[a-z0-9]([a-z0-9-]{1,61}[a-z0-9])$'
    for cloud in props['provider']['enum']:
        assert cloud in props, f'provider {cloud} has no spec.{cloud} block'
        assert any(f"has(self.{cloud})" in r['rule'] for r in schema['x-kubernetes-validations'])
    assert 'managed-by' in props['tags']['x-kubernetes-validations'][0]['rule']
    if 'deletionPolicy' in props:
        assert 'default' not in props['deletionPolicy'], 'deletionPolicy must not have a schema default'


@pytest.mark.parametrize('xrd', RESOURCE_XRDS, ids=lambda p: p.name)
def test_reference_supported_fields_in_schema(xrd):
    _, schema = spec_schema(xrd)
    ref = yaml.safe_load((xrd / 'reference.yaml').read_text())
    for cloud, c in ref['clouds'].items():
        names = [(v.get('submodule'), v['name']) for v in c['variables']]  # submodule: one sub-block per submodule
        assert len(names) == len(set(names)), f'{cloud}: duplicate variables in reference.yaml'
        for v in c['variables']:
            assert v['status'] in ('supported', 'unsupported'), v
            if v['status'] == 'supported':
                assert schema_has(schema, f"{cloud}.{v['field']}"), f"{cloud}.{v['field']} not in schema"
            else:
                assert v.get('reason'), f"{v['name']}: unsupported needs a reason"


@pytest.mark.parametrize('xrd', RESOURCE_XRDS, ids=lambda p: p.name)
def test_baseline_guardrail_valid(xrd):
    _, schema = spec_schema(xrd)
    g = yaml.safe_load((xrd / 'examples' / 'guardrail-baseline.yaml').read_text())
    assert validate(g, schema) == []


@pytest.mark.parametrize('xrd', DATA_XRDS, ids=lambda p: p.name)
def test_data_source_shape(xrd):
    d, schema = spec_schema(xrd)
    assert d['spec']['names']['kind'].endswith('Lookup')
    assert d['apiVersion'] == 'apiextensions.crossplane.io/v2' and d['spec']['scope'] == 'Namespaced'
    props = schema['properties']
    assert 'deletionPolicy' not in props and 'provider' in schema['required']
    for cloud in props['provider']['enum']:
        assert cloud in props and any(f"has(self.{cloud})" in r['rule'] for r in schema['x-kubernetes-validations'])
    status = d['spec']['versions'][0]['schema']['openAPIV3Schema']['properties']['status']['properties']
    assert {'found', 'lastChecked', 'message'} <= set(status)


# Allow statements that cannot be scoped by the managed-by tag, and why. Anything else that
# changes AWS must carry a managed-by condition (AGENTS.md "Provider IAM").
UNSCOPED = {
    'EnableAbac': 'S3 evaluates bucket tags only after ABAC is on',
    'PassReplicationRole': 'iam:PassRole to the replication role the consumer names',
    'CacheUseReferencedResources': 'using (not changing) subnet/parameter/security groups, snapshots, global groups',
    'CacheFinalSnapshot': 'the final snapshot does not exist before the delete',
    'GlobalDatastoresUntaggable': 'global replication groups cannot be tagged',
    'SecurityGroupInAnyVpc': 'using (not changing) the VPC',
    'SecurityGroupTagOnCreate': 'scoped by ec2:CreateAction instead',
    'SecurityGroupRulePrefixLists': 'using (not changing) prefix lists',
    'LogDelivery': 'log delivery APIs have no resource',
    'ServiceLinkedRole': 'scoped by iam:AWSServiceName',
    'RdsUseReferencedResources': 'using (not changing) subnet/parameter/option groups, snapshots, the parent cluster',
    'RdsFinalSnapshot': 'the final cluster snapshot does not exist before the delete',
    'RdsBlueGreenGreenCopy': 'RDS creates and promotes the green copy under internal names with the caller\'s permissions; '
                             'they cannot be scoped by name or tag (Aurora blue/green upgrades, database function)',
    'RdsFinalSnapshotOfOldCluster': 'the final snapshot of the old blue/green cluster does not exist before the delete',
    'PassDatabaseRoles': 'iam:PassRole to the monitoring / feature roles the consumer names (scoped by iam:PassedToService)',
    'RdsManagedSecret': 'RDS-managed master secrets carry RDS tags, not ours (scoped by the rds! name prefix)',
    'Route53ValidationRecords': 'Route53 records cannot be tagged and ChangeResourceRecordSets has no tag condition (scoped to CNAMEs named _*)',
    'PopulateNewTables': 'restore, S3 import and replica creation write items into a new table that has no tags yet',
    'MountTargetNetworkInterfaces': "EFS creates/deletes/modifies the mount target ENI with the caller's EC2 permissions; the ENI carries no tags",
    'Route53Records': 'Route53 records cannot be tagged and ChangeResourceRecordSets has no tag condition (scoped to every record type but NS/SOA; narrow Resource to your zone ARNs)',
    'SubscriptionsUntaggable': 'SNS subscriptions cannot be tagged (creating one is scoped by its topic: sns:Subscribe)',
}
READ = ('Describe', 'Get', 'List')


@pytest.mark.parametrize('xrd', RESOURCE_XRDS, ids=lambda p: p.name)
def test_provider_policy_scoped_by_tag(xrd):
    for f in sorted((xrd / 'iam').glob('*.json')):  # provider-policy.json, and function-policy.json where the function changes AWS
        _assert_scoped(xrd, json.loads(f.read_text()))


def _assert_scoped(xrd, policy):
    for st in policy['Statement']:
        actions = st['Action'] if isinstance(st['Action'], list) else [st['Action']]
        if st['Effect'] != 'Allow' or all(a.split(':')[1].startswith(READ) for a in actions):
            continue
        keys = [k for op in (st.get('Condition') or {}).values() for k in op]
        assert any(k.endswith('Tag/managed-by') for k in keys) or st['Sid'] in UNSCOPED, \
            f'{xrd.name}: statement {st["Sid"]} changes AWS without a managed-by condition'


@pytest.mark.parametrize('xrd', [p for p in RESOURCE_XRDS if (p / 'examples' / 'guardrail-baseline.yaml').exists()],
                         ids=lambda p: p.name)
def test_usage_shows_the_baseline_guardrail(xrd):
    """USAGE.md quotes examples/guardrail-baseline.yaml verbatim, so the docs can't drift from the file."""
    baseline = (xrd / 'examples' / 'guardrail-baseline.yaml').read_text().rstrip('\n')
    assert f'```yaml\n{baseline}\n```' in (xrd / 'USAGE.md').read_text(), \
        f'{xrd.name}/USAGE.md: "Baseline Guardrail" must quote examples/guardrail-baseline.yaml verbatim'
