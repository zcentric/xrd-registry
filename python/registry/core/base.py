"""RegistryComposite: everything every XRD shares. See AGENTS.md "Composition pattern"."""
import json

from crossplane.pythonic import BaseComposite

from . import API_VERSION
from .deletion import management_policies
from .guardrails import evaluate
from .tags import merge, org_tags, reserved_used


def plain(value) -> dict | list | str | int | float | bool | None:
    """function-pythonic wrapper -> plain Python (missing/unknown -> None)."""
    return json.loads(format(value, 'jsonc')) if value else None


class RegistryComposite(BaseComposite):
    CLOUDS: dict = {}           # provider name -> module with compose(composite)
    OWNS_RESOURCES = True       # False for data-source (Lookup) XRDs
    PROVIDER_CONFIG = {'kind': 'ClusterProviderConfig', 'name': 'default'}

    def compose(self):
        spec = plain(self.spec) or {}
        self.xr_name = str(self.metadata.name)
        self.xr_namespace = str(self.metadata.namespace) if self.metadata.namespace else ''
        provider = spec.get('provider')

        if provider not in self.CLOUDS:
            return self._reject('UnsupportedProvider',
                                f'spec.provider {provider!r} is not implemented (supported: {", ".join(self.CLOUDS)})')
        if bad := reserved_used(spec.get('tags')):
            return self._reject('ReservedTag', f'spec.tags may not set platform tags: {", ".join(bad)}')

        guardrails = [plain(r.observed) for r in self.requireds.guardrails('Guardrail', API_VERSION, labels={})]  # {} = every Guardrail
        ns_labels = {}
        if self.xr_namespace:
            ns = self.requireds.namespace('Namespace', 'v1', name=self.xr_namespace)
            ns_labels = (plain(ns[0].metadata.labels) or {}) if len(ns) else {}

        ev = evaluate(spec, self.xr_name, self.xr_namespace, ns_labels, str(self.kind), guardrails)
        if not ev.ok:
            reason = 'GuardrailInvalid' if ev.invalid else 'GuardrailConflict' if ev.conflicts else 'GuardrailViolation'
            return self._reject(reason, '; '.join(ev.invalid + ev.conflicts + ev.violations))

        self.effective = ev.effective
        self.cloud_spec = ev.effective.get(provider) or {}
        self.deletion_policy = ev.deletion_policy
        self.tags = merge(spec.get('tags'), org_tags(self.xr_namespace, self.xr_name))

        self.CLOUDS[provider].compose(self)

        if self.OWNS_RESOURCES:
            policies = management_policies(self.deletion_policy)
            for _, resource in self.resources:
                if '.m.upbound.io/' in str(resource.apiVersion):  # namespaced provider MRs
                    resource.spec.managementPolicies = policies
                    resource.spec.providerConfigRef = self.PROVIDER_CONFIG

        self.status.guardrails = {'applied': ev.applied, 'exceptions': ev.exceptions}
        if not self.status.message:
            self.status.message = 'Ready' if self.ready else 'Reconciling'

    def _reject(self, reason: str, message: str):
        # Fatal: Crossplane applies nothing from this run, existing composed resources stay untouched.
        self.results.fatal(reason, message)
        self.status.message = f'{reason}: {message}'
        self.ready = False
