"""AWS rendering for Registry. Mirrors terraform-aws-modules/ecr/aws 3.2.1 main.tf (repository resources only;
registry-wide settings are not modelled, see reference.yaml).

c.cloud_spec already has Guardrail defaults/locks and the root fields applied. managementPolicies and
providerConfigRef are applied by RegistryComposite afterwards.
"""
import json

from registry.core.base import plain
from registry.xrds.queue.aws import _clean, _merge, _principals, _statement

API = 'ecr.aws.m.upbound.io/v1beta1'
PUBLIC_API = 'ecrpublic.aws.m.upbound.io/v1beta1'

# Module variable defaults (camelCased). Never in the schema: Guardrails must see unset as unset.
MODULE_DEFAULTS = {'attachRepositoryPolicy': True, 'createLifecyclePolicy': True, 'createRepositoryPolicy': True,
                   'repositoryImageScanOnPush': True, 'repositoryImageTagMutability': 'IMMUTABLE',
                   'repositoryLifecyclePolicy': '', 'repositoryType': 'private'}
PRIVATE_READ = ['ecr:GetAuthorizationToken', 'ecr:BatchCheckLayerAvailability', 'ecr:BatchGetImage',
                'ecr:DescribeImageScanFindings', 'ecr:DescribeImages', 'ecr:DescribeRepositories',
                'ecr:GetDownloadUrlForLayer', 'ecr:GetLifecyclePolicy', 'ecr:GetLifecyclePolicyPreview',
                'ecr:GetRepositoryPolicy', 'ecr:ListImages', 'ecr:ListTagsForResource']
PRIVATE_WRITE = ['ecr:PutImage', 'ecr:InitiateLayerUpload', 'ecr:UploadLayerPart', 'ecr:CompleteLayerUpload']
PUBLIC_READ = ['ecr-public:BatchGetImage', 'ecr-public:GetDownloadUrlForLayer']
PUBLIC_WRITE = ['ecr-public:BatchCheckLayerAvailability', 'ecr-public:CompleteLayerUpload',
                'ecr-public:InitiateLayerUpload', 'ecr-public:PutImage', 'ecr-public:UploadLayerPart']


def policy(s, public, partition, account):
    """The module's data.aws_iam_policy_document.repository."""
    read, rw = s.get('repositoryReadAccessArns') or [], s.get('repositoryReadWriteAccessArns') or []
    aws = lambda ids: _principals([{'type': 'AWS', 'identifiers': ids}])  # noqa: E731
    if public:
        out = [{'Sid': 'PublicReadOnly', 'Effect': 'Allow', 'Principal': aws(read or ['*']), 'Action': PUBLIC_READ}]
    else:
        out = [{'Sid': 'PrivateReadOnly', 'Effect': 'Allow',
                'Principal': aws(read + rw or [f'arn:{partition}:iam::{account}:root']), 'Action': PRIVATE_READ}]
        if lam := s.get('repositoryLambdaReadAccessArns'):
            out.append({'Sid': 'PrivateLambdaReadOnly', 'Effect': 'Allow', 'Principal': {'Service': 'lambda.amazonaws.com'},
                        'Action': ['ecr:BatchGetImage', 'ecr:GetDownloadUrlForLayer'],
                        'Condition': {'StringLike': {'aws:sourceArn': lam[0] if len(lam) == 1 else lam}}})
    if rw:
        out.append({'Sid': 'ReadWrite', 'Effect': 'Allow', 'Principal': aws(rw), 'Action': PUBLIC_WRITE if public else PRIVATE_WRITE})
    # repository policies name no Resource: the statement applies to its repository
    _merge(out, [_statement(k, v, None) for k, v in (s.get('repositoryPolicyStatements') or {}).items()])
    return json.dumps({'Version': '2012-10-17', 'Statement': out}, separators=(',', ':'))


def compose(c):
    s = {**MODULE_DEFAULTS, **{k: v for k, v in c.cloud_spec.items() if v is not None}}
    region, name, public = s['region'], c.effective['name'], s['repositoryType'] == 'public'
    force = c.deletion_policy == 'Force'
    kms, enc = s.get('repositoryKmsKey'), s.get('repositoryEncryptionType')
    if kms and enc != 'KMS':
        raise ValueError(f'aws.repositoryKmsKey needs aws.repositoryEncryptionType KMS (is {enc or "unset: AES256"})')
    if public and (kms or enc):
        raise ValueError('aws.repositoryType public: ECR Public repositories have no encryption settings')
    if public and region != 'us-east-1':
        raise ValueError(f'aws.repositoryType public: ECR Public exists only in us-east-1 (aws.region is {region})')

    def mr(key, kind, for_provider, api=API):
        r = c.resources[key](kind, api)
        r.spec.forProvider = _clean({'region': region, **for_provider})
        return r

    if public:
        repo = mr('repository', 'Repository', {'tags': c.tags, 'forceDestroy': force,
                                                'catalogData': _clean(s.get('publicRepositoryCatalogData') or {}) or None},
                  PUBLIC_API)
    else:
        repo = mr('repository', 'Repository', {
            'tags': c.tags, 'forceDelete': force, 'imageTagMutability': s['repositoryImageTagMutability'],
            'imageScanningConfiguration': {'scanOnPush': s['repositoryImageScanOnPush']},
            'encryptionConfiguration': [_clean({'encryptionType': enc, 'kmsKey': kms})] if enc or kms else None,
            'imageTagMutabilityExclusionFilter': s.get('repositoryImageTagMutabilityExclusionFilter')})
    repo.metadata.annotations['crossplane.io/external-name'] = name
    obs = plain(repo.observed.status.atProvider) or {}
    last = c.observed_status.get('aws') or {}  # a live repository's ARN, should the provider briefly not report it
    arn = obs.get('arn') or last.get('repositoryArn')
    url = obs.get('repositoryUri' if public else 'repositoryUrl') or last.get('repositoryUrl')

    # The policies follow once the repository exists (the default policy names its account).
    if arn:
        partition, account = arn.split(':')[1], arn.split(':')[4]
        doc = policy(s, public, partition, account) if s['createRepositoryPolicy'] else s.get('repositoryPolicy')
        if not doc and (public or s['attachRepositoryPolicy']):
            raise ValueError('aws.repositoryPolicy is required when aws.createRepositoryPolicy is false '
                             '(or set aws.attachRepositoryPolicy false)')
        if public:
            mr('repository-policy', 'RepositoryPolicy', {'repositoryName': name, 'policy': doc}, PUBLIC_API)
        else:
            if s['attachRepositoryPolicy']:
                mr('repository-policy', 'RepositoryPolicy', {'repository': name, 'policy': doc})
            # shortcut: the module creates a lifecycle policy even when it is empty (AWS rejects ""); we skip it then
            if s['createLifecyclePolicy'] and s['repositoryLifecyclePolicy']:
                mr('lifecycle-policy', 'LifecyclePolicy', {'repository': name, 'policy': s['repositoryLifecyclePolicy']})
    outputs = {'repositoryName': name if arn else None, 'repositoryArn': arn,
               'repositoryRegistryId': obs.get('registryId') or last.get('repositoryRegistryId'), 'repositoryUrl': url}
    for k, v in outputs.items():
        if v:
            c.status.aws[k] = v

    # the app-facing connection Secret, written once the repository exists. No credentials: apps use their own role.
    c.publish_connection({'REGISTRY_URL': url, 'REGISTRY_HOST': url and url.split('/')[0], 'REGISTRY_NAME': name,
                          'REGISTRY_REGION': region}, required=('REGISTRY_URL',))
