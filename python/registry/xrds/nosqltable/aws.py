"""AWS rendering for NoSqlTable. Mirrors terraform-aws-modules/dynamodb-table/aws 5.5.3 (main.tf, autoscaling.tf).

The module picks one of three aws_dynamodb_table variants: `this` (no autoscaling), `autoscaled` (ignores read/write
capacity changes) and `autoscaled_gsi_ignore` (also ignores GSI changes, and omits import / throughput / witness).
Terraform's ignore_changes maps to spec.initProvider: set on create, not enforced afterwards.

c.cloud_spec already has Guardrail defaults/locks and the root fields applied. managementPolicies and
providerConfigRef are applied by RegistryComposite afterwards.
"""
import re

from registry.core.base import plain

API = 'dynamodb.aws.m.upbound.io/v1beta1'
SCALING = 'appautoscaling.aws.m.upbound.io/v1beta1'

# Module variable defaults (camelCased; hack/tfschema.py … defaults). Never in the schema.
MODULE_DEFAULTS = {
    'autoscalingDefaults': {'scaleInCooldown': 0, 'scaleOutCooldown': 0, 'targetValue': 70},
    'autoscalingEnabled': False, 'billingMode': 'PAY_PER_REQUEST', 'ignoreChangesGlobalSecondaryIndex': False,
    'pointInTimeRecoveryEnabled': False, 'serverSideEncryptionEnabled': False, 'streamEnabled': False,
    'ttlAttributeName': '', 'ttlEnabled': False}
PASSED = ('billingMode', 'hashKey', 'rangeKey', 'streamEnabled', 'streamViewType', 'tableClass', 'restoreDateTime',
          'restoreSourceName', 'restoreSourceTableArn', 'restoreToLatestTime')
POLICY_KEYS = ('scaleInCooldown', 'scaleOutCooldown', 'targetValue')


def _clean(v):
    """Drop None and empty lists recursively (TF null / no dynamic blocks)."""
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items() if x is not None and x != []}
    if isinstance(v, list):
        return [_clean(x) for x in v]
    return v


def _gsi(g: dict, throughput: bool) -> dict:
    keys = [{'attributeName': g['hashKey'], 'keyType': 'HASH'}]
    if g.get('rangeKey'):
        keys.append({'attributeName': g['rangeKey'], 'keyType': 'RANGE'})
    out = {'name': g['name'], 'keySchema': keys, 'projectionType': g['projectionType'],
           'readCapacity': g.get('readCapacity'), 'writeCapacity': g.get('writeCapacity'),
           'nonKeyAttributes': g.get('nonKeyAttributes')}
    if throughput:
        out.update(onDemandThroughput=g.get('onDemandThroughput'), warmThroughput=g.get('warmThroughput'))
    return out


def _import(t: dict | None) -> dict | None:
    if not t:
        return None
    return {'inputFormat': t['inputFormat'], 'inputCompressionType': t.get('inputCompressionType'),
            'inputFormatOptions': t.get('inputFormatOptions'),
            's3BucketSource': {'bucket': t['bucket'], 'bucketOwner': t.get('bucketOwner'), 'keyPrefix': t.get('keyPrefix')}}


def _protection(c, s) -> bool:
    """deletionProtectionEnabled follows deletionPolicy; an explicit contradicting value is rejected."""
    protect = c.deletion_policy == 'Retain'
    if s.get('deletionProtectionEnabled') is not None and s['deletionProtectionEnabled'] != protect:
        raise ValueError(f'spec.aws.deletionProtectionEnabled {s["deletionProtectionEnabled"]} contradicts deletionPolicy '
                         f'{c.deletion_policy} (Retain turns protection on, Delete/Force off)')
    return protect


def compose(c):
    s = {**MODULE_DEFAULTS, **{k: v for k, v in c.cloud_spec.items() if v is not None}}
    region, name = s['region'], c.effective['name']
    scaled, gsi_ignore = s['autoscalingEnabled'], s['autoscalingEnabled'] and s['ignoreChangesGlobalSecondaryIndex']
    if s.get('serverSideEncryptionKmsKeyArn') and not s['serverSideEncryptionEnabled']:
        raise ValueError('spec.aws.serverSideEncryptionKmsKeyArn needs serverSideEncryptionEnabled: true')

    def mr(key, kind, api, for_provider, external=None):
        r = c.resources[key](kind, api)
        r.spec.forProvider = _clean({'region': region, **for_provider})
        if external:
            r.metadata.annotations['crossplane.io/external-name'] = external
        return r

    fp = {f: s.get(f) for f in PASSED}
    fp.update({
        'deletionProtectionEnabled': _protection(c, s),
        'readCapacity': s.get('readCapacity'), 'writeCapacity': s.get('writeCapacity'),
        'ttl': {'enabled': s['ttlEnabled'], 'attributeName': s['ttlAttributeName']},
        'pointInTimeRecovery': {'enabled': s['pointInTimeRecoveryEnabled'],
                                'recoveryPeriodInDays': s.get('pointInTimeRecoveryPeriodInDays')},
        'attribute': s.get('attributes'),
        'localSecondaryIndex': s.get('localSecondaryIndexes'),
        'globalSecondaryIndex': [_gsi(g, not gsi_ignore) for g in s.get('globalSecondaryIndexes') or []],
        'replica': s.get('replicaRegions'),
        'serverSideEncryption': {'enabled': s['serverSideEncryptionEnabled'], 'kmsKeyArn': s.get('serverSideEncryptionKmsKeyArn')},
        'tags': {**c.tags, 'Name': name},  # module adds Name; org tags are in c.tags
    })
    if not gsi_ignore:
        fp.update(importTable=_import(s.get('importTable')), onDemandThroughput=s.get('onDemandThroughput'),
                  warmThroughput=s.get('warmThroughput'))
    if not scaled:
        fp['globalTableWitness'] = s.get('globalTableWitness')
    # ignore_changes: the autoscaler owns capacity (and GSIs with ignoreChangesGlobalSecondaryIndex) once the table exists
    ignored = ('readCapacity', 'writeCapacity') + (('globalSecondaryIndex',) if gsi_ignore else ()) if scaled else ()
    init = {k: fp.pop(k) for k in ignored}
    table = mr('table', 'Table', API, fp, external=name)
    if init := _clean(init):
        table.spec.initProvider = init

    obs = plain(table.observed.status.atProvider) or {}
    last = c.observed_status.get('aws') or {}  # a live table's ARN, should the provider briefly not report it
    arn = obs.get('arn') or last.get('tableArn')
    if arn:  # sub-resources name the table: they follow once it exists
        if s.get('resourcePolicy') is not None:
            mr('resource-policy', 'ResourcePolicy', API, {
                'resourceArn': arn, 'policy': s['resourcePolicy'].replace('__DYNAMODB_TABLE_ARN__', arn)})
        if scaled:
            _autoscaling(c, s, mr, name)

    replicas = {r['regionName']: r for r in obs.get('replica') or []}
    outputs = {'tableArn': arn, 'tableId': obs.get('id') or last.get('tableId'),
               'tableStreamArn': obs.get('streamArn') or last.get('tableStreamArn'),
               'tableStreamLabel': obs.get('streamLabel') or last.get('tableStreamLabel'),
               'tableReplicas': replicas or None,
               'tableReplicaArns': {k: r.get('arn') for k, r in replicas.items()} or None,
               'tableReplicaStreamArns': {k: r.get('streamArn') for k, r in replicas.items()} or None,
               'tableReplicaStreamLabels': {k: r.get('streamLabel') for k, r in replicas.items()} or None}
    for k, v in outputs.items():
        if v:
            c.status.aws[k] = v

    # the app-facing connection Secret, written once the table exists. No credentials: apps use their own role.
    c.publish_connection({'NOSQLTABLE_NAME': name, 'NOSQLTABLE_ARN': arn, 'NOSQLTABLE_REGION': region,
                          'NOSQLTABLE_STREAM_ARN': outputs['tableStreamArn']}, required=('NOSQLTABLE_ARN',))


def _autoscaling(c, s, mr, name):
    """autoscaling.tf: a scalable target + target-tracking policy per table read/write and per index read/write."""
    defaults = {**MODULE_DEFAULTS['autoscalingDefaults'], **s['autoscalingDefaults']}

    def scale(key, resource_id, dimension, metric, lo, hi, settings):
        mr(f'{key}-target', 'Target', SCALING, {
            'maxCapacity': hi, 'minCapacity': lo, 'resourceId': resource_id, 'scalableDimension': dimension,
            'serviceNamespace': 'dynamodb', 'tags': c.tags})  # the IAM policy needs managed-by here
        mr(f'{key}-policy', 'Policy', SCALING, {
            'policyType': 'TargetTrackingScaling', 'resourceId': resource_id, 'scalableDimension': dimension,
            'serviceNamespace': 'dynamodb', 'targetTrackingScalingPolicyConfiguration': {
                'predefinedMetricSpecification': {'predefinedMetricType': metric},
                **{k: settings.get(k, defaults[k]) for k in POLICY_KEYS}}},
           external=f'{metric}:{resource_id}')

    for io in ('read', 'write'):
        settings = s.get(f'autoscaling{io.title()}') or {}
        if settings:
            minimum = s.get(f'{io}Capacity')
            if minimum is None:
                raise ValueError(f'spec.aws.autoscaling{io.title()} needs spec.aws.{io}Capacity (the minimum capacity)')
            scale(f'table-{io}', f'table/{name}', f'dynamodb:table:{io.title()}CapacityUnits',
                  f'DynamoDB{io.title()}CapacityUtilization', minimum, settings['maxCapacity'], settings)
    for index, settings in (s.get('autoscalingIndexes') or {}).items():
        key = 'index-' + re.sub(r'[^a-z0-9-]', '-', index.lower())
        for io in ('read', 'write'):
            scale(f'{key}-{io}', f'table/{name}/index/{index}', f'dynamodb:index:{io.title()}CapacityUnits',
                  f'DynamoDB{io.title()}CapacityUtilization', settings[f'{io}MinCapacity'], settings[f'{io}MaxCapacity'],
                  settings)
