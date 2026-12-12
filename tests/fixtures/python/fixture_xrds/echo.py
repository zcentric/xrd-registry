"""Test-only XRD: one S3 bucket, used to exercise RegistryComposite."""
import types

from registry.core.base import RegistryComposite


def _compose_aws(c):
    r = c.resources.bucket('Bucket', 's3.aws.m.upbound.io/v1beta1')
    r.metadata.name = c.effective['name']
    r.spec.forProvider = {'region': c.cloud_spec['region'], 'tags': c.tags,
                          **({'objectLockEnabled': c.cloud_spec['objectLockEnabled']}
                             if 'objectLockEnabled' in c.cloud_spec else {})}


class Echo(RegistryComposite):
    CLOUDS = {'aws': types.SimpleNamespace(compose=_compose_aws)}
