"""spec.encryptionKey: a customer-managed key per cloud, checked against the XR's region (keys are regional)."""
import re

AWS = re.compile(r'^arn:aws[a-z-]*:kms:([a-z0-9-]+):\d{12}:(key|alias)/.+$')
GCP = re.compile(r'^projects/[^/]+/locations/([^/]+)/keyRings/[^/]+/cryptoKeys/[^/]+$')


def key_for(eff: dict, cloud: str, region: str | None, aliases: bool = True) -> str | None:
    """The effective spec.encryptionKey.<cloud>, validated; None when unset. ValueError names the field."""
    key = (eff.get('encryptionKey') or {}).get(cloud)
    if not key:
        return None
    m = (AWS if cloud == 'aws' else GCP).match(key)
    if m and cloud == 'aws' and not aliases and m.group(2) == 'alias':
        raise ValueError(f'spec.encryptionKey.aws: use the key ARN, not an alias ({key})')
    if not m:
        shape = 'arn:aws:kms:<region>:<account>:key/<id>' if cloud == 'aws' else \
            'projects/<p>/locations/<region>/keyRings/<ring>/cryptoKeys/<key>'
        raise ValueError(f'spec.encryptionKey.{cloud}: {key!r} is not a key ({shape})')
    if region and m.group(1) != region:
        raise ValueError(f'spec.encryptionKey.{cloud}: the key is in {m.group(1)}, this resource in {region} '
                         '(keys are regional: scope the Guardrail to the region, e.g. with namespaceSelector)')
    return key


def resolve_ref(c, cloud: str) -> bool:
    """spec.encryptionKeyRef: fill effective encryptionKey.<cloud> from the named KeyLookup.

    False while the lookup is missing or not ready (the base then waits and keeps live resources).
    A key already set (by the consumer or a Guardrail lock) must be the same key, by key or alias ARN."""
    ref = c.effective.get('encryptionKeyRef')
    if not ref:
        return True
    st = c.require('KeyLookup', ref['name'])
    if st is None:
        return False
    found = st.get(cloud) or {}
    key = found.get('keyArn' if cloud == 'aws' else 'keyName')
    if not key:
        raise ValueError(f'spec.encryptionKeyRef: KeyLookup {ref["name"]} has no {cloud} key '
                         f'(is it a provider: {cloud} lookup?)')
    keys = c.effective.setdefault('encryptionKey', {})
    if keys.get(cloud) and keys[cloud] not in (key, found.get('aliasArn')):
        raise ValueError(f'spec.encryptionKeyRef: KeyLookup {ref["name"]} finds {key}, '
                         f'but spec.encryptionKey.{cloud} is {keys[cloud]}')
    keys.setdefault(cloud, key)
    return True
