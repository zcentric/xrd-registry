"""Fix for function-pythonic v0.7.1 required resources that resolve to zero objects.

Upstream re-requests a requirement whenever its result is empty (`if not required`). From the
second reconcile on, Crossplane sends last reconcile's results up front; with no Guardrails in
the cluster that result is empty, the function asks again, Crossplane sees unchanged
requirements and stops at pass 1, so the compose never completes. Here a requirement counts
as supplied when Crossplane sent it, even with zero items.
shortcut: patches FunctionRunner.get_requireds; drop when upstream checks presence, not emptiness.
"""
from crossplane import pythonic
from crossplane.pythonic import function as _function


def _get_requireds(self, step, composite) -> list[str]:
    supplied = (composite.request.extra_resources if composite.crossplane_v1
                else composite.request.required_resources)
    requireds: list[str] = []
    for name, required in composite.requireds:
        if len(required.kind) and len(required.apiVersion):
            r = pythonic.Map(kind=required.kind, apiVersion=required.apiVersion)
            if len(required.namespace):
                r.namespace = required.namespace
            if len(required.matchName):
                r.matchName = required.matchName
            for key, value in required.matchLabels:
                r.matchLabels[key] = value
            if r != step.requireds[name]:
                step.requireds[name] = r
                if name not in supplied:
                    requireds.append(name)
    return requireds


_function.FunctionRunner.get_requireds = _get_requireds
