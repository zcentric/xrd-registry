"""AWS rendering for __KIND__. Build MRs from c.cloud_spec only.

Tags, managementPolicies and guardrails are applied by RegistryComposite afterwards;
do not set them here.
"""


def compose(c):
    spec = c.cloud_spec
    # r = c.resources.main('<Kind>', '<group>.aws.m.upbound.io/v1beta1')
    # r.metadata.name = c.spec.name
    # r.spec.forProvider.region = spec.region
    # c.status.aws.arn = r.status.atProvider.arn
    raise NotImplementedError('new-xrd skill fills this in')
