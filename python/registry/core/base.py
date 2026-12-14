"""RegistryComposite: everything every XRD shares. See AGENTS.md "Composition pattern"."""
import base64
import json
import os

from crossplane.pythonic import BaseComposite

from . import API_VERSION, common, compat, keys  # noqa: F401  (compat patches function-pythonic on import)
from .deletion import management_policies
from .guardrails import evaluate
from .tags import merge, org_tags, reserved_used


def plain(value) -> dict | list | str | int | float | bool | None:
    """function-pythonic wrapper -> plain Python (missing/unknown -> None)."""
    return json.loads(format(value, 'jsonc')) if value else None


class RegistryComposite(BaseComposite):
    CLOUDS: dict = {}           # provider name -> module with compose(composite)
    COMMON = None               # optional module: entries(effective) -> root fields mapped per cloud (core/common.py)
    OWNS_RESOURCES = True       # False for data-source (Lookup) XRDs
    PROVIDER_CONFIG = {'kind': 'ClusterProviderConfig', 'name': 'default'}
    SETTINGS_NAME = 'xrd-registry-settings'   # ConfigMap the chart writes in its release namespace

    def compose(self):
        spec = plain(self.spec) or {}
        self.xr_name = str(self.metadata.name)
        self.xr_namespace = str(self.metadata.namespace) if self.metadata.namespace else ''
        self._waiting: list[str] = []
        self.observe_only: set[str] = set()  # composed resource names Crossplane must never change or delete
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
        if not isinstance(ev.effective.get(provider), dict):
            ev.effective[provider] = {}
        self.cloud_spec = ev.effective[provider]
        self.deletion_policy = ev.deletion_policy
        self.tags = merge(spec.get('tags'), org_tags(self.xr_namespace, self.xr_name))

        try:
            if keys.resolve_ref(self, provider):  # False: the KeyLookup isn't ready, wait (below)
                if self.COMMON:
                    if bad := common.apply(self.COMMON.entries(self.effective), provider, spec, self.cloud_spec, ev.locks):
                        return self._reject('GuardrailViolation', '; '.join(bad))
                self.CLOUDS[provider].compose(self)
        except ValueError as e:  # cloud code rejects spec combinations the schema cannot express
            return self._reject('InvalidSpec', str(e))

        if self._waiting:
            # A dependency is missing/not ready. Never return fewer resources than exist (Crossplane
            # would delete them): drop whatever cloud code started and re-desire what is observed.
            for name in [n for n, _ in self.resources]:
                del self.resources[name]
            self.keep_observed()
            for key, value in self.observed_status.items():  # last-known outputs (endpoints) stay published
                if key not in ('conditions', 'message', 'guardrails'):
                    self.status[key] = value
            self.status.message = 'Waiting for ' + '; '.join(self._waiting)
            self.ready = False

        if self.OWNS_RESOURCES:
            policies = management_policies(self.deletion_policy)
            for name, resource in self.resources:
                if '.m.upbound.io/' in str(resource.apiVersion):  # namespaced provider MRs
                    resource.spec.managementPolicies = ['Observe'] if name in self.observe_only else policies
                    resource.spec.providerConfigRef = self.PROVIDER_CONFIG

        self.status.guardrails = {'applied': ev.applied, 'exceptions': ev.exceptions}
        if not self.status.message:  # readiness itself is the Ready condition Crossplane derives
            self.status.message = 'Composed'

    @property
    def observed_status(self) -> dict:
        """The XR's status as Crossplane last stored it (plain dict)."""
        return plain(self.request.observed.composite.resource.status) or {}

    @property
    def requirements_pending(self) -> bool:
        """True on a pass whose output Crossplane will discard: a required resource is not supplied yet.
        Check it before expensive side effects (cloud API calls in lookups)."""
        supplied = self.request.required_resources
        return any(name not in supplied for name, _ in self.requireds)

    def require(self, kind: str, name: str) -> dict | None:
        """Status of a registry XR `kind`/`name` in this XR's namespace once it is Ready, else None.

        On None, cloud code returns immediately; the base then keeps the observed resources
        and reports what it is waiting for (AGENTS.md "Data sources and dependencies")."""
        found = self.requireds[f'{kind.lower()}-{name}'](kind, API_VERSION, namespace=self.xr_namespace, name=name)
        obj = plain(found[0].observed) if len(found) else None
        status = (obj or {}).get('status') or {}
        if any(c.get('type') == 'Ready' and c.get('status') == 'True' for c in status.get('conditions') or []):
            return status
        self._waiting.append(f'{kind} {name}: ' + ('not found' if obj is None else status.get('message') or 'not ready'))
        return None

    def keep_observed(self):
        """Desire every observed composed resource exactly as it is."""
        for name, observed in self.request.observed.resources:
            o = plain(observed.resource) or {}
            meta = o.get('metadata') or {}
            # everything but status: a Secret's data/type would be dropped (and wiped by apply) otherwise
            self.resources[name] = {
                **{k: v for k, v in o.items() if k not in ('metadata', 'status')},
                'metadata': {k: meta[k] for k in ('name', 'labels', 'annotations') if k in meta}}

    CONNECTION_RESOURCE = 'connection-secret'

    def publish_connection(self, values: dict, required: tuple = ()):
        """Compose the app-facing connection Secret (spec.writeConnectionSecretToRef.name, default
        `<kind>-<metadata.name>`, e.g. cache-sessions). It first appears once every `required` key has a value (a pod
        using it waits until then instead of starting half-configured). Keys missing later (None) keep
        their last published value, so an endpoint the provider briefly stops reporting stays."""
        previous = (plain(self.request.observed.resources[self.CONNECTION_RESOURCE].resource) or {}).get('data') or {} \
            if self.CONNECTION_RESOURCE in self.request.observed.resources else {}
        if not previous and any(values.get(k) in (None, '') for k in required):
            return
        data = {k: base64.b64decode(v).decode() for k, v in previous.items()}
        data.update({k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in values.items() if v not in (None, '')})
        if not data:
            return
        ref = (plain(self.spec.writeConnectionSecretToRef) or {}).get('name')
        self.connectionSecret = {'name': ref or f'{str(self.kind).lower()}-{self.xr_name}', 'resourceName': self.CONNECTION_RESOURCE}
        for key, value in sorted(data.items()):
            self.connection[key] = value

    def secret_value(self, name: str, key: str) -> str | None:
        """A key of a Secret in this XR's namespace (e.g. a token the consumer created), or None."""
        found = self.requireds[f'secret-{name}']('Secret', 'v1', namespace=self.xr_namespace, name=name)
        data = (plain(found[0].observed) or {}).get('data') or {} if len(found) else {}
        return base64.b64decode(data[key]).decode() if key in data else None

    def setting(self, key: str) -> str | None:
        """A value from the registry settings ConfigMap (chart values), or None."""
        ns = os.environ.get('XRD_REGISTRY_NAMESPACE', 'crossplane-system')
        cm = self.requireds.settings('ConfigMap', 'v1', namespace=ns, name=self.SETTINGS_NAME)
        return (plain(cm[0].data) or {}).get(key) if len(cm) else None

    def _reject(self, reason: str, message: str):
        if self.requirements_pending:
            # Guardrails/settings/dependencies not supplied yet: the verdict could be wrong (a setting reads as unset,
            # no Guardrail applies). Crossplane stops at a fatal result and would never send them, so don't fail this
            # pass; it calls again with them and the spec is judged then.
            return
        # Fatal: Crossplane applies nothing from this run, existing composed resources stay untouched.
        self.results.fatal(reason, message)
        self.status.message = f'{reason}: {message}'
        self.ready = False
