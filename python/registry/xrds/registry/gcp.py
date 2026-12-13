"""GCP rendering for Registry: GoogleCloudPlatform/artifact-registry/google 0.9.0 main.tf (an Artifact Registry
repository plus reader/writer IAM members; the VPC-SC config is not modelled, see reference.yaml).

c.cloud_spec already has Guardrail defaults/locks and the root fields applied. managementPolicies and
providerConfigRef are applied by RegistryComposite afterwards.
"""
import hashlib
import re

from registry.core.base import plain
from registry.xrds.topic.gcp import _clean

API = 'artifact.gcp.m.upbound.io/v1beta1'

# Module variable defaults (camelCased). Never in the schema: Guardrails must see unset as unset.
# format has no module default; a Registry is a container registry, so DOCKER.
MODULE_DEFAULTS = {'cleanupPolicyDryRun': False, 'mode': 'STANDARD_REPOSITORY', 'format': 'DOCKER'}
ROLES = {'readers': 'roles/artifactregistry.reader', 'writers': 'roles/artifactregistry.writer'}
REPO_ID = re.compile(r'^[a-z]([a-z0-9-]*[a-z0-9])?$')


def _remote(r):
    if r is None:
        return None
    creds = r.get('upstreamCredentials')
    return {**r, 'disableUpstreamValidation': r.get('disableUpstreamValidation', True),  # module: optional(bool, true)
            'upstreamCredentials': {'usernamePasswordCredentials': creds} if creds else None}


def compose(c):
    s = {**MODULE_DEFAULTS, **{k: v for k, v in c.cloud_spec.items() if v is not None}}
    name, location, project = c.effective['name'], s['location'], c.setting('gcpProject')
    if not REPO_ID.match(name):
        raise ValueError(f'spec.name {name!r}: Artifact Registry repository ids start with a letter')
    if bad := sorted(set(s.get('members') or {}) - set(ROLES)):
        raise ValueError(f'gcp.members: keys must be readers and/or writers, not {", ".join(bad)}')

    def mr(key, kind, for_provider):
        r = c.resources[key](kind, API)
        r.spec.forProvider = _clean({'project': project, 'location': location, **for_provider})
        return r

    repo = mr('repository', 'RegistryRepository', {
        'format': s['format'], 'mode': s['mode'], 'description': s.get('description'), 'labels': c.tags,
        'kmsKeyName': s.get('kmsKeyName'), 'dockerConfig': s.get('dockerConfig'), 'mavenConfig': s.get('mavenConfig'),
        'virtualRepositoryConfig': s.get('virtualRepositoryConfig'),
        'remoteRepositoryConfig': _remote(s.get('remoteRepositoryConfig')),
        'cleanupPolicyDryRun': s['cleanupPolicyDryRun'],
        'cleanupPolicies': [{'id': k, **v} for k, v in sorted((s.get('cleanupPolicies') or {}).items())] or None})
    repo.metadata.annotations['crossplane.io/external-name'] = name

    for group, role in ROLES.items():
        for member in (s.get('members') or {}).get(group) or []:
            # keyed by member like the module's for_each, hashed to a valid resource name
            m = mr(f'{group[:-1]}-{hashlib.sha256(member.encode()).hexdigest()[:10]}', 'RegistryRepositoryIAMMember',
                   {'role': role, 'member': member})
            m.spec.forProvider.repository = repo.status.atProvider.name  # unknown until the repository exists: waits

    obs = plain(repo.observed.status.atProvider) or {}
    outputs = {'artifactId': obs.get('id'), 'artifactName': obs.get('name'),
               'createTime': obs.get('createTime'), 'updateTime': obs.get('updateTime')}
    for k, v in outputs.items():
        if v:
            c.status.gcp[k] = v
    url = obs.get('registryUri')
    c.publish_connection({'REGISTRY_URL': url, 'REGISTRY_HOST': url and url.split('/')[0], 'REGISTRY_NAME': name,
                          'REGISTRY_REGION': location, 'REGISTRY_PROJECT': obs.get('project') or project},
                         required=('REGISTRY_URL',))
