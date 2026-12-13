"""Registry (aws) on OrbStack k8s + aws-emulator. Run: make up install && make e2e XRD=registry"""
import json
import subprocess
from pathlib import Path

import pytest
import yaml
from botocore.exceptions import ClientError

from conftest import K, apply, condition, get, kubectl, secret_data, wait_for

pytestmark = pytest.mark.e2e
EX = Path('xrds/registry/examples')
XR = 'registry.platform.zcentric.com'
ACCOUNT = '000000000000'  # aws-emulator's account
CONFIG = 'sha256:44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a'  # sha256 of b'{}'


def registry(ns, name, **spec):
    x = yaml.safe_load((EX / 'minimal.yaml').read_text())
    x['metadata'] = {'name': 'r', 'namespace': ns}
    x['spec'].update({'name': name, **spec})
    return x


def ready(ns, name='r'):
    return wait_for(lambda: condition(get(XR, name, ns), 'Ready').get('status') == 'True' and get(XR, name, ns),
                    what=f'{ns}/{name} Ready')


@pytest.fixture(scope='module')
def ecr(aws):
    return aws('ecr')


def repo(ecr, name):
    try:
        return ecr.describe_repositories(repositoryNames=[name])['repositories'][0]
    except ClientError:
        return None


def repo_policy(ecr, name):
    try:
        return json.loads(ecr.get_repository_policy(repositoryName=name)['policyText'])
    except ClientError:
        return None


@pytest.fixture
def guarded(namespace):
    """Baseline Guardrail scoped to this test's namespace only."""
    kubectl('label', 'namespace', namespace, f'xrd-e2e={namespace}')
    g = yaml.safe_load((EX / 'guardrail-baseline.yaml').read_text())
    g['metadata']['name'] = namespace
    g['spec']['namespaceSelector'] = {'matchLabels': {'xrd-e2e': namespace}}
    apply(g)
    wait_for(lambda: (get('guardrail.platform.zcentric.com', namespace) or {}).get('status', {}).get('valid') is True,
             what='Guardrail valid')
    yield namespace
    kubectl('delete', 'guardrail.platform.zcentric.com', namespace, check=False)


def test_minimal_ready_with_default_policy(namespace, ecr):
    name = f'{namespace}-min'
    apply(registry(namespace, name, deletionPolicy='Delete'))
    xr = ready(namespace)
    r = repo(ecr, name)
    assert r['imageTagMutability'] == 'IMMUTABLE' and r['imageScanningConfiguration']['scanOnPush'] is True
    assert xr['status']['aws']['repositoryArn'] == r['repositoryArn']
    # provider IAM scopes ECR by this tag (xrds/registry/iam/provider-policy.json)
    tags = {t['Key']: t['Value'] for t in ecr.list_tags_for_resource(resourceArn=r['repositoryArn'])['tags']}
    assert tags['managed-by'] == 'crossplane'
    pol = wait_for(lambda: repo_policy(ecr, name), what='module default repository policy')
    assert pol['Statement'][0]['Sid'] == 'PrivateReadOnly'
    conn = secret_data('registry-r', namespace)  # what CI reads
    assert conn['REGISTRY_URL'] == r['repositoryUri'] and conn['REGISTRY_NAME'] == name
    assert conn['REGISTRY_HOST'] == r['repositoryUri'].split('/')[0]
    kubectl('delete', XR, 'r', '-n', namespace, '--wait', '--timeout=3m')
    wait_for(lambda: repo(ecr, name) is None, what='repository deleted')


def test_full_lifecycle_policy_and_mutable_tags(namespace, ecr):
    name = f'{namespace}-full'
    aws = yaml.safe_load((EX / 'full.yaml').read_text())['spec']['aws']
    aws.pop('repositoryEncryptionType')
    root = f'arn:aws:iam::{ACCOUNT}:root'  # principals in a repository policy must exist
    aws.update(repositoryReadAccessArns=[root], repositoryReadWriteAccessArns=[root])
    aws['repositoryPolicyStatements']['crossAccountPull']['principals'] = [{'type': 'AWS', 'identifiers': [root]}]
    apply(registry(namespace, name, deletionPolicy='Delete', immutableTags=False, aws=aws))
    ready(namespace)
    assert repo(ecr, name)['imageTagMutability'] == 'MUTABLE'
    lc = wait_for(lambda: ecr.get_lifecycle_policy(repositoryName=name)['lifecyclePolicyText'], what='lifecycle policy')
    assert json.loads(lc)['rules'][0]['action'] == {'type': 'expire'}
    sids = [s['Sid'] for s in wait_for(lambda: repo_policy(ecr, name), what='policy')['Statement']]
    assert sids == ['PrivateReadOnly', 'ReadWrite', 'CrossAccountPull']


def test_baseline_guardrail_reaches_aws(guarded, ecr):
    name = f'{guarded}-g'
    apply(registry(guarded, name, deletionPolicy='Delete', aws={'region': 'us-east-1', 'repositoryImageScanOnPush': True}))
    xr = ready(guarded)
    assert xr['status']['guardrails']['applied'] == [guarded]
    r = repo(ecr, name)
    assert r['imageTagMutability'] == 'IMMUTABLE' and r['imageScanningConfiguration']['scanOnPush'] is True


def test_violation_rejected(guarded, ecr):
    name = f'{guarded}-bad'
    apply(registry(guarded, name, aws={'region': 'us-east-1', 'repositoryImageScanOnPush': False}))
    xr = wait_for(lambda: condition(get(XR, 'r', guarded), 'Synced').get('status') == 'False' and get(XR, 'r', guarded),
                  what='Synced=False')
    assert 'repositoryImageScanOnPush' in condition(xr, 'Synced')['message'] and guarded in condition(xr, 'Synced')['message']
    assert repo(ecr, name) is None


def test_force_deletes_repository_with_images(namespace, ecr):
    name = f'{namespace}-force'
    apply(registry(namespace, name, deletionPolicy='Force'))
    ready(namespace)
    up = ecr.initiate_layer_upload(repositoryName=name)['uploadId']
    ecr.upload_layer_part(repositoryName=name, uploadId=up, partFirstByte=0, partLastByte=1, layerPartBlob=b'{}')
    ecr.complete_layer_upload(repositoryName=name, uploadId=up, layerDigests=[CONFIG])
    manifest = json.dumps({'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.manifest.v1+json',
                           'config': {'mediaType': 'application/vnd.oci.image.config.v1+json', 'size': 2,
                                      'digest': CONFIG},
                           'layers': []})
    ecr.put_image(repositoryName=name, imageManifest=manifest, imageTag='v1')
    kubectl('delete', XR, 'r', '-n', namespace, '--wait', '--timeout=3m')
    wait_for(lambda: repo(ecr, name) is None, what='repository force-deleted')


def test_retain_keeps_repository(namespace, ecr):
    name = f'{namespace}-keep'
    apply(registry(namespace, name))
    ready(namespace)
    kubectl('delete', XR, 'r', '-n', namespace, '--wait', '--timeout=3m')
    assert repo(ecr, name) is not None
    ecr.delete_repository(repositoryName=name, force=True)  # the emulator keeps state until restart


def test_schema_rejects_bad_specs(namespace):
    def rejected(obj):
        r = subprocess.run(K + ['apply', '--dry-run=server', '-f', '-'], input=json.dumps(obj), text=True, capture_output=True)
        return r.returncode != 0 and r.stderr
    assert 'should match' in rejected(registry(namespace, 'Bad_Name'))
    no_block = registry(namespace, 'ok-name')
    del no_block['spec']['aws']
    assert 'spec.aws is required' in rejected(no_block)
    assert 'spec.gcp is required' in rejected(registry(namespace, 'ok-name', provider='gcp'))
