"""Guardrail XR: validates itself against its target XRD and reports in status.

Composes nothing. XRs read Guardrails directly (registry.core.base); an invalid
Guardrail (status.valid false) makes every XR it targets fail closed.
"""
from crossplane.pythonic import BaseComposite

from registry.core import API_GROUP
from registry.core.base import plain
from registry.core.guardrails import validate


class Guardrail(BaseComposite):
    def compose(self):
        g = {'metadata': plain(self.metadata) or {}, 'spec': plain(self.spec) or {}}
        kind = (g['spec'].get('target') or {}).get('kind')
        xrds = [plain(x.observed) for x in self.requireds.xrds(
            'CompositeResourceDefinition', 'apiextensions.crossplane.io/v2', labels={})]
        schema = None
        for xrd in xrds:
            if xrd['spec'].get('group') == API_GROUP and xrd['spec']['names']['kind'] == kind:
                version = next(v for v in xrd['spec']['versions'] if v.get('referenceable'))
                schema = version['schema']['openAPIV3Schema']['properties']['spec']
        problems = validate(g, schema)
        self.status.valid = not problems
        self.status.problems = problems
        self.status.message = 'Valid' if not problems else f'{len(problems)} problem(s); XRs of kind {kind} are blocked'
        self.ready = not problems
