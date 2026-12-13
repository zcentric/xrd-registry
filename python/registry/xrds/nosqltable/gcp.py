"""GCP rendering for NoSqlTable: GoogleCloudPlatform/firestore/google 0.4.0 main.tf, resource by resource (a Firestore
database plus its composite indexes and single-field configurations). Backup schedules are not modelled: provider-gcp
has no namespaced MR for them.

c.cloud_spec already has Guardrail defaults/locks and the root fields applied. managementPolicies and
providerConfigRef are applied by RegistryComposite afterwards. Firestore databases take no labels, so spec.tags
and the org tags are not applied here (the GCP provider is not scoped by tags).
"""
import re

from registry.core.base import plain

API = 'firestore.gcp.m.upbound.io/v1beta1'

# Module variable defaults (camelCased; hack/tfschema.py … defaults). Never in the schema.
# deleteProtectionState is not here: it follows deletionPolicy.
MODULE_DEFAULTS = {'concurrencyMode': 'PESSIMISTIC', 'databaseEdition': 'STANDARD', 'databaseType': 'FIRESTORE_NATIVE',
                   'pointInTimeRecoveryEnablement': 'POINT_IN_TIME_RECOVERY_ENABLED'}
DATABASE_ID = re.compile(r'^[a-z][a-z0-9-]{2,61}[a-z0-9]$')
SCOPES = (('ascendingIndexQueryScope', {'order': 'ASCENDING'}), ('descendingIndexQueryScope', {'order': 'DESCENDING'}),
          ('arrayIndexQueryScope', {'arrayConfig': 'CONTAINS'}))


def _clean(v):
    """Drop None recursively. Empty objects stay: `ttlConfig: {}` / `flat: {}` are blocks that switch something on."""
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items() if x is not None}
    if isinstance(v, list):
        return [_clean(x) for x in v]
    return v


def _key(*parts) -> str:
    return '-'.join(re.sub(r'[^a-z0-9-]', '-', str(p).lower()) for p in parts)


def _protection(c, s) -> str:
    """deleteProtectionState follows deletionPolicy; an explicit contradicting value is rejected."""
    state = 'DELETE_PROTECTION_' + ('ENABLED' if c.deletion_policy == 'Retain' else 'DISABLED')
    if s.get('deleteProtectionState') not in (None, state):
        raise ValueError(f'spec.gcp.deleteProtectionState {s["deleteProtectionState"]} contradicts deletionPolicy '
                         f'{c.deletion_policy} (Retain turns protection on, Delete/Force off)')
    return state


def compose(c):
    s = {**MODULE_DEFAULTS, **{k: v for k, v in c.cloud_spec.items() if v is not None}}
    name = c.effective['name']
    if not DATABASE_ID.fullmatch(name):
        raise ValueError(f'spec.name {name!r}: a Firestore database id is 4-63 characters and starts with a letter')
    project = c.setting('gcpProject')

    def mr(key, kind, for_provider, external=None):
        r = c.resources[key](kind, API)
        r.spec.forProvider = _clean({'project': project, **for_provider})
        if external:
            r.metadata.annotations['crossplane.io/external-name'] = external
        return r

    db = mr('database', 'Database', {
        'locationId': s['location'], 'type': s['databaseType'], 'concurrencyMode': s['concurrencyMode'],
        'deleteProtectionState': _protection(c, s), 'pointInTimeRecoveryEnablement': s['pointInTimeRecoveryEnablement'],
        'databaseEdition': s['databaseEdition'],
        'deletionPolicy': 'DELETE',  # module default; Retain orphans through managementPolicies instead
        'cmekConfig': {'kmsKeyName': s['kmsKeyName']} if s.get('kmsKeyName') else None}, external=name)
    obs = plain(db.observed.status.atProvider) or {}
    last = c.observed_status.get('gcp') or {}

    indexes, fields = {}, {}
    if obs.get('id') or last.get('databaseId'):  # indexes and fields need the database: they follow once it exists
        for ix in s.get('compositeIndexConfiguration') or []:
            indexes[ix['indexId']] = mr(_key('index', ix['indexId']), 'Index', {
                'database': name, 'collection': ix['collection'], 'queryScope': ix.get('queryScope', 'COLLECTION'),
                'apiScope': ix.get('apiScope', 'ANY_API'), 'density': ix.get('density'), 'multikey': ix.get('multikey'),
                'fields': [{'fieldPath': f['fieldPath'], 'order': f.get('order'), 'arrayConfig': f.get('arrayConfig'),
                            'vectorConfig': {'dimension': f['vectorConfig']['dimension'], 'flat': {}}
                            if f.get('vectorConfig') else None} for f in ix['fields']]})
        for fc in s.get('fieldConfiguration') or []:
            fields[f'{fc["collection"]}#{fc["field"]}'] = mr(_key('field', fc['collection'], fc['field']), 'Field', {
                'database': name, 'collection': fc['collection'],
                'ttlConfig': {} if fc.get('ttlEnabled') else None,
                # the module always sends index_config: no scopes = single-field indexing off for this field
                'indexConfig': {'indexes': [{**cfg, 'queryScope': scope} for field, cfg in SCOPES
                                            for scope in fc.get(field) or []]}}, external=fc['field'])

    def ids(rs):
        return [i for i in ((plain(r.observed.status.atProvider) or {}).get('id') for r in rs.values()) if i] or None

    db_id = obs.get('id') or last.get('databaseId')
    outputs = {'databaseResourceId': name if db_id else None, 'databaseId': db_id,
               'compositeIndexIds': ids(indexes), 'fieldIds': ids(fields)}
    for k, v in outputs.items():
        if v:
            c.status.gcp[k] = v

    # the app-facing connection Secret, written once the database exists. No credentials: apps use their own identity.
    c.publish_connection({'NOSQLTABLE_NAME': name, 'NOSQLTABLE_ID': db_id, 'NOSQLTABLE_REGION': s['location'],
                          'NOSQLTABLE_PROJECT': obs.get('project') or project}, required=('NOSQLTABLE_ID',))
