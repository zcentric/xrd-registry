"""Render tests for Registry on AWS (ECR) and GCP (Artifact Registry; render only, no emulator).
Guardrail engine itself: tests/core."""
import base64
import json
from pathlib import Path

import yaml

from harness import fatal, run

REGISTRY = 'registry.xrds.registry.Registry'
EX = Path('xrds/registry/examples')
NS = {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': 'default'}}
SETTINGS = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'xrd-registry-settings', 'namespace': 'crossplane-system'},
            'data': {'gcpProject': 'proj-1'}}
CLUSTER = [NS, SETTINGS]
KEY = 'arn:aws:kms:us-east-1:111122223333:key/abcd'
GKEY = 'projects/proj-1/locations/us-central1/keyRings/r/cryptoKeys/k'
ORG = {'managed-by': 'crossplane', 'xr-namespace': 'default', 'xr-name': 'images'}
RETAIN = ['Observe', 'Create', 'Update', 'LateInitialize']


def example(name):
    return yaml.safe_load((EX / f'{name}.yaml').read_text())


def xr(cloud=None, ex='minimal', **spec):
    x = example(ex)
    x['spec'].update(spec)
    p = x['spec']['provider']
    x['spec'][p] = {**x['spec'].get(p, {}), **(cloud or {})}
    return x


def gxr(gcp=None, **spec):
    return xr(gcp, ex='gcp-minimal', **spec)


def live(out):
    """Observed state after everything from `out` was created."""
    obs = {}
    for k, v in out['resources'].items():
        if 'spec' not in v:
            continue
        name = v.get('metadata', {}).get('annotations', {}).get('crossplane.io/external-name', k)
        if v['apiVersion'].startswith('artifact.'):
            at = {'id': f'projects/proj-1/locations/us-central1/repositories/{name}', 'name': name, 'project': 'proj-1',
                  'registryUri': f'us-central1-docker.pkg.dev/proj-1/{name}', 'createTime': '2026-12-12T00:00:00Z'}
        else:
            at = {'arn': f'arn:aws:ecr:us-east-1:111122223333:repository/{name}', 'registryId': '111122223333',
                  'repositoryUrl': f'111122223333.dkr.ecr.us-east-1.amazonaws.com/{name}',
                  'repositoryUri': f'public.ecr.aws/abc/{name}'}
        obs[k] = {**v, 'status': {'atProvider': at}}
    return obs


def render(x, cluster=CLUSTER, rounds=3):
    """Render like successive reconciles: each round observes what the previous one desired."""
    out = run(x, REGISTRY, cluster=cluster)
    for _ in range(rounds - 1):
        if fatal(out):
            break
        out = run(x, REGISTRY, observed=live(out), cluster=cluster)
    return out


def fp(out, key):
    return out['resources'][key]['spec']['forProvider']


def ok(out):
    assert not fatal(out), fatal(out)
    return out


def secret(out):
    return {k: base64.b64decode(v).decode() for k, v in out['resources']['connection-secret']['data'].items()}


def statements(out):
    return json.loads(fp(out, 'repository-policy')['policy'])['Statement']


# ---- AWS ---------------------------------------------------------------------------------

def test_aws_minimal_repository_then_default_policy():
    first = ok(run(example('minimal'), REGISTRY, cluster=CLUSTER))
    assert set(first['resources']) == {'repository'}
    out = ok(render(example('minimal')))
    assert set(out['resources']) == {'repository', 'repository-policy', 'connection-secret'}  # empty lifecycle: skipped
    r = out['resources']['repository']
    assert (r['apiVersion'], r['kind']) == ('ecr.aws.m.upbound.io/v1beta1', 'Repository')
    assert r['metadata']['annotations']['crossplane.io/external-name'] == 'example-images'
    assert fp(out, 'repository') == {'region': 'us-east-1', 'tags': ORG, 'forceDelete': False,
                                     'imageTagMutability': 'IMMUTABLE', 'imageScanningConfiguration': {'scanOnPush': True}}
    assert fp(out, 'repository-policy')['repository'] == 'example-images'
    st = statements(out)
    assert [s['Sid'] for s in st] == ['PrivateReadOnly']
    assert st[0]['Principal'] == {'AWS': 'arn:aws:iam::111122223333:root'} and 'Resource' not in st[0]
    assert out['xr']['status']['aws']['repositoryUrl'] == '111122223333.dkr.ecr.us-east-1.amazonaws.com/example-images'
    assert secret(out) == {'REGISTRY_URL': '111122223333.dkr.ecr.us-east-1.amazonaws.com/example-images',
                           'REGISTRY_HOST': '111122223333.dkr.ecr.us-east-1.amazonaws.com',
                           'REGISTRY_NAME': 'example-images', 'REGISTRY_REGION': 'us-east-1'}
    assert out['resources']['connection-secret']['metadata']['name'] == 'registry-images'


def test_aws_full_example():
    out = ok(render(example('full')))
    r = fp(out, 'repository')
    assert r['encryptionConfiguration'] == [{'encryptionType': 'KMS'}] and r['imageTagMutability'] == 'IMMUTABLE'
    assert r['tags']['team'] == 'a'
    st = statements(out)
    assert [s['Sid'] for s in st] == ['PrivateReadOnly', 'ReadWrite', 'CrossAccountPull']
    assert st[0]['Principal']['AWS'] == ['arn:aws:iam::111122223333:role/ci-publisher', 'arn:aws:iam::111122223333:role/eks-nodes']
    assert st[1]['Action'][0] == 'ecr:PutImage'
    assert st[2] == {'Sid': 'CrossAccountPull', 'Effect': 'Allow', 'Principal': {'AWS': 'arn:aws:iam::444455556666:root'},
                     'Action': ['ecr:BatchGetImage', 'ecr:GetDownloadUrlForLayer']}
    assert json.loads(fp(out, 'lifecycle-policy')['policy'])['rules'][0]['action'] == {'type': 'expire'}
    assert out['resources']['connection-secret']['metadata']['name'] == 'api-registry'


def test_aws_lambda_read_and_given_policy():
    st = statements(ok(render(xr({'repositoryLambdaReadAccessArns': ['arn:aws:lambda:us-east-1:1:function:f']}))))
    assert st[1]['Sid'] == 'PrivateLambdaReadOnly' and st[1]['Principal'] == {'Service': 'lambda.amazonaws.com'}
    doc = json.dumps({'Version': '2012-10-17', 'Statement': []})
    out = ok(render(xr({'createRepositoryPolicy': False, 'repositoryPolicy': doc})))
    assert fp(out, 'repository-policy')['policy'] == doc
    assert 'repositoryPolicy is required' in fatal(render(xr({'createRepositoryPolicy': False})))[0]
    assert 'repository-policy' not in ok(render(xr({'attachRepositoryPolicy': False})))['resources']


def test_aws_public_repository():
    out = ok(render(xr({'repositoryType': 'public', 'publicRepositoryCatalogData': {'aboutText': 'hi'}})))
    r = out['resources']['repository']
    assert (r['apiVersion'], r['kind']) == ('ecrpublic.aws.m.upbound.io/v1beta1', 'Repository')
    assert fp(out, 'repository') == {'region': 'us-east-1', 'tags': ORG, 'forceDestroy': False, 'catalogData': {'aboutText': 'hi'}}
    assert fp(out, 'repository-policy')['repositoryName'] == 'example-images'
    assert statements(out)[0] == {'Sid': 'PublicReadOnly', 'Effect': 'Allow', 'Principal': {'AWS': '*'},
                                  'Action': ['ecr-public:BatchGetImage', 'ecr-public:GetDownloadUrlForLayer']}
    assert secret(out)['REGISTRY_HOST'] == 'public.ecr.aws'
    assert 'us-east-1' in fatal(render(xr({'region': 'eu-west-1', 'repositoryType': 'public'})))[0]


def test_aws_encryption_key_and_immutable_tags_root_fields():
    out = ok(render(xr(encryptionKey={'aws': KEY}, immutableTags=False)))
    assert fp(out, 'repository')['encryptionConfiguration'] == [{'encryptionType': 'KMS', 'kmsKey': KEY}]
    assert fp(out, 'repository')['imageTagMutability'] == 'MUTABLE'
    # a cloud field the consumer set wins over the root mapping
    x = xr({'repositoryImageTagMutability': 'IMMUTABLE_WITH_EXCLUSION', 'repositoryImageTagMutabilityExclusionFilter':
            [{'filter': 'latest', 'filterType': 'WILDCARD'}]}, immutableTags=True)
    assert fp(ok(render(x)), 'repository')['imageTagMutability'] == 'IMMUTABLE_WITH_EXCLUSION'
    assert 'us-west-2' in fatal(render(xr(encryptionKey={'aws': KEY.replace('us-east-1', 'us-west-2')})))[0]
    assert 'KMS' in fatal(render(xr({'repositoryKmsKey': KEY, 'repositoryEncryptionType': 'AES256'})))[0]


def test_baseline_guardrail_defaults_locks_forbidden():
    g = example('guardrail-baseline')
    out = ok(render(xr(), cluster=CLUSTER + [g]))
    assert fp(out, 'repository')['imageScanningConfiguration'] == {'scanOnPush': True}
    assert 'Delete' not in out['resources']['repository']['spec']['managementPolicies']
    assert 'repositoryImageScanOnPush' in fatal(render(xr({'repositoryImageScanOnPush': False}), cluster=CLUSTER + [g]))[0]
    assert 'repositoryType' in fatal(render(xr({'repositoryType': 'public'}), cluster=CLUSTER + [g]))[0]
    assert fatal(render(xr(deletionPolicy='Force'), cluster=CLUSTER + [g]))
    # the immutableTags default reaches GCP, whose own default is mutable
    assert fp(ok(render(gxr(), cluster=CLUSTER + [g])), 'repository')['dockerConfig'] == {'immutableTags': True}
    assert fp(ok(render(gxr(immutableTags=False), cluster=CLUSTER + [g])), 'repository')['dockerConfig'] == {'immutableTags': False}


def test_deletion_policies():
    retain = render(xr())['resources']
    assert retain['repository']['spec']['managementPolicies'] == RETAIN
    assert retain['repository-policy']['spec']['managementPolicies'] == RETAIN
    assert fp(render(xr(deletionPolicy='Delete')), 'repository')['forceDelete'] is False
    for policy in ('Delete', 'Force'):
        assert render(xr(deletionPolicy=policy))['resources']['repository']['spec']['managementPolicies'] == ['*']
    assert fp(render(xr(deletionPolicy='Force')), 'repository')['forceDelete'] is True
    g = render(gxr(deletionPolicy='Retain'))['resources']
    assert g['repository']['spec']['managementPolicies'] == RETAIN


def test_org_tags_win_and_reserved_rejected():
    out = ok(render(xr(tags={'team': 'a'})))
    assert fp(out, 'repository')['tags'] == {'team': 'a', **ORG}
    assert fp(ok(render(gxr(tags={'team': 'a'}))), 'repository')['labels'] == {'team': 'a', **ORG}
    assert fatal(render(xr(tags={'managed-by': 'me'})))


def test_live_repository_keeps_policy_when_arn_briefly_missing():
    out = ok(render(xr()))
    obs = live(out)
    obs['repository']['status']['atProvider'] = {}
    x = xr()
    x['status'] = out['xr']['status']
    again = ok(run(x, REGISTRY, observed=obs, cluster=CLUSTER))
    assert 'repository-policy' in again['resources']


# ---- GCP ---------------------------------------------------------------------------------

def test_gcp_minimal_repository():
    out = ok(render(example('gcp-minimal')))
    assert set(out['resources']) == {'repository', 'connection-secret'}
    r = out['resources']['repository']
    assert (r['apiVersion'], r['kind']) == ('artifact.gcp.m.upbound.io/v1beta1', 'RegistryRepository')
    assert r['metadata']['annotations']['crossplane.io/external-name'] == 'example-images'
    assert fp(out, 'repository') == {'project': 'proj-1', 'location': 'us-central1', 'format': 'DOCKER',
                                     'mode': 'STANDARD_REPOSITORY', 'labels': ORG, 'cleanupPolicyDryRun': False}
    assert secret(out) == {'REGISTRY_URL': 'us-central1-docker.pkg.dev/proj-1/example-images',
                           'REGISTRY_HOST': 'us-central1-docker.pkg.dev', 'REGISTRY_NAME': 'example-images',
                           'REGISTRY_REGION': 'us-central1', 'REGISTRY_PROJECT': 'proj-1'}
    assert out['xr']['status']['gcp']['artifactId'] == 'projects/proj-1/locations/us-central1/repositories/example-images'


def test_gcp_full_example():
    out = ok(render(example('gcp-full')))
    r = fp(out, 'repository')
    assert r['dockerConfig'] == {'immutableTags': True} and r['description'] == 'API service images'
    assert r['cleanupPolicies'] == [
        {'id': 'delete-untagged', 'action': 'DELETE', 'condition': {'tagState': 'UNTAGGED', 'olderThan': '604800s'}},
        {'id': 'keep-recent', 'action': 'KEEP', 'mostRecentVersions': {'keepCount': 30}}]
    members = {fp(out, k)['role']: fp(out, k) for k in out['resources'] if k.startswith(('reader-', 'writer-'))}
    assert set(members) == {'roles/artifactregistry.reader', 'roles/artifactregistry.writer'}
    w = members['roles/artifactregistry.writer']
    assert w['member'] == 'serviceAccount:ci-publisher@my-project.iam.gserviceaccount.com'
    assert (w['repository'], w['location'], w['project']) == ('example-api', 'us-central1', 'proj-1')


def test_gcp_members_wait_for_repository_and_bad_keys_rejected():
    first = ok(run(gxr({'members': {'readers': ['user:a@example.com']}}), REGISTRY, cluster=CLUSTER))
    assert set(first['resources']) == {'repository'}
    assert 'readers and/or writers' in fatal(render(gxr({'members': {'admins': ['user:a@example.com']}})))[0]


def test_gcp_remote_repository_defaults_upstream_validation_off():
    out = ok(render(gxr({'mode': 'REMOTE_REPOSITORY', 'remoteRepositoryConfig': {
        'dockerRepository': {'publicRepository': 'DOCKER_HUB'},
        'upstreamCredentials': {'username': 'u', 'passwordSecretVersion': 'projects/p/secrets/s/versions/1'}}})))
    assert fp(out, 'repository')['remoteRepositoryConfig'] == {
        'dockerRepository': {'publicRepository': 'DOCKER_HUB'}, 'disableUpstreamValidation': True,
        'upstreamCredentials': {'usernamePasswordCredentials': {'username': 'u',
                                                                'passwordSecretVersion': 'projects/p/secrets/s/versions/1'}}}


def test_gcp_encryption_key_and_root_field_checks():
    assert fp(ok(render(gxr(encryptionKey={'gcp': GKEY}))), 'repository')['kmsKeyName'] == GKEY
    assert 'europe-west1' in fatal(render(gxr(encryptionKey={'gcp': GKEY.replace('us-central1', 'europe-west1')})))[0]
    assert 'DOCKER' in fatal(render(gxr({'format': 'NPM'}, immutableTags=True)))[0]
    assert 'start with a letter' in fatal(render(gxr(name='1images')))[0]
