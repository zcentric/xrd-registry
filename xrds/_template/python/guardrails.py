"""Platform-owned policy for __KIND__. Only the platform team edits this file.

Every `locked` variable in xrds/__NAME__/reference.yaml must be covered here.
"""
from registry.core.guardrails import Forbidden, Locked  # noqa: F401

GUARDRAILS = {
    'aws': [
        # Locked('<Kind>', 'spec.forProvider.<field>', <value>),
        # Forbidden('aws.<field>', ['<bad>'], '<why, shown to the user>'),
    ],
}
