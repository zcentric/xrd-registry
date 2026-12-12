"""AWS rendering for Queue. Mirrors terraform-aws-modules/sqs/aws 5.2.2 main.tf, resource by resource.

c.cloud_spec already has Guardrail defaults/locks and the root fields applied. managementPolicies and
providerConfigRef are applied by RegistryComposite afterwards.
"""
import json

from registry.core.base import plain
from registry.core.tags import RESERVED, org_tags

API = 'sqs.aws.m.upbound.io/v1beta1'

# Module variable defaults (camelCased). Never in the schema: Guardrails must see unset as unset.
MODULE_DEFAULTS = {
    'createDlq': False, 'createDlqQueuePolicy': False, 'createDlqRedriveAllowPolicy': True,
    'createQueuePolicy': False, 'dlqSqsManagedSseEnabled': True, 'fifoQueue': False, 'sqsManagedSseEnabled': True,
}

# Queue settings the dead-letter queue takes from the source queue unless its dlq<Field> is set (module coalesce).
DLQ_INHERITS = ('contentBasedDeduplication', 'deduplicationScope', 'delaySeconds', 'fifoThroughputLimit',
                'kmsDataKeyReusePeriodSeconds', 'messageRetentionSeconds', 'receiveWaitTimeSeconds',
                'visibilityTimeoutSeconds')


def _clean(d):
    """Drop None values (TF null = attribute not set)."""
    return {k: v for k, v in d.items() if v is not None}


def _one(v):
    """aws_iam_policy_document renders a one-element list as a scalar."""
    return v[0] if isinstance(v, list) and len(v) == 1 else v


def _principals(ps):
    if ps is None:
        return None
    if len(ps) == 1 and ps[0]['type'] == '*' and ps[0]['identifiers'] == ['*']:
        return '*'
    out = {}
    for p in ps:
        out.setdefault(p['type'], []).extend(p['identifiers'])
    return {k: _one(sorted(v)) for k, v in out.items()}


def _statement(key, st, arn):
    """One queue_policy_statements entry, as aws_iam_policy_document renders it."""
    cond = {}
    for c in (st.get('condition') or []) + (st.get('conditions') or []):
        cond.setdefault(c['test'], {})[c['variable']] = _one(c['values'])
    return _clean({
        'Sid': st.get('sid') or key, 'Effect': st.get('effect') or 'Allow',
        'Principal': _principals(st.get('principals')), 'NotPrincipal': _principals(st.get('notPrincipals')),
        'Action': _one(st.get('actions')), 'NotAction': _one(st.get('notActions')),
        'Resource': _one(st['resources'] if st.get('resources') is not None else [arn]),
        'NotResource': _one(st.get('notResources')), 'Condition': cond or None})


def _merge(into, statements):
    """Same-Sid statements replace earlier ones; Sid-less ones are appended."""
    for s in statements:
        i = next((n for n, x in enumerate(into) if s.get('Sid') and x.get('Sid') == s['Sid']), None)
        if i is None:
            into.append(s)
        else:
            into[i] = s


def _docs(field, docs):
    out = []
    for i, d in enumerate(docs or []):
        try:
            st = json.loads(d).get('Statement', [])
        except (json.JSONDecodeError, AttributeError):
            raise ValueError(f'aws.{field}[{i}] is not a JSON policy document') from None
        out.extend(st if isinstance(st, list) else [st])
    return out


def policy(s, prefix, arn):
    """source documents <- statements <- override documents (aws_iam_policy_document semantics)."""
    sources, overrides = (('sourceQueuePolicyDocuments', 'overrideQueuePolicyDocuments') if not prefix
                          else ('sourceDlqQueuePolicyDocuments', 'overrideDlqQueuePolicyDocuments'))
    statements = s.get('dlqQueuePolicyStatements' if prefix else 'queuePolicyStatements') or {}
    out = []
    _merge(out, _docs(sources, s.get(sources)))
    _merge(out, [_statement(k, v, arn) for k, v in statements.items()])
    _merge(out, _docs(overrides, s.get(overrides)))
    return json.dumps({'Version': '2012-10-17', 'Statement': out}, separators=(',', ':'))


def _name(base, fifo):
    base = base[:-5] if base.endswith('.fifo') else base
    return f'{base}.fifo' if fifo else base


def compose(c):
    s = {**MODULE_DEFAULTS, **{k: v for k, v in c.cloud_spec.items() if v is not None}}
    region, fifo = s['region'], s['fifoQueue']
    name = _name(c.effective['name'], fifo)
    kms = s.get('kmsMasterKeyId')

    def mr(key, kind, for_provider):
        r = c.resources[key](kind, API)
        r.spec.forProvider = _clean({'region': region, **for_provider})
        return r

    q = mr('queue', 'Queue', {
        'name': name, 'fifoQueue': fifo, 'tags': c.tags,
        **{f: s.get(f) for f in DLQ_INHERITS + ('maxMessageSize',)},
        'kmsMasterKeyId': kms, 'sqsManagedSseEnabled': None if kms else s['sqsManagedSseEnabled']})
    obs = plain(q.observed.status.atProvider) or {}
    last = c.observed_status.get('aws') or {}  # a live queue's ARN, should the provider briefly not report it
    arn, url = obs.get('arn') or last.get('queueArn'), obs.get('url') or last.get('queueUrl')

    dlq_obs = {}
    if s['createDlq']:
        dlq_kms = s.get('dlqKmsMasterKeyId') or kms
        bad = sorted(k for k in s.get('dlqTags') or {} if k in RESERVED)
        if bad:
            raise ValueError(f'aws.dlqTags: {", ".join(bad)} are platform tags and cannot be set')
        dlq = mr('dlq', 'Queue', {
            'name': _name(s.get('dlqName') or f'{c.effective["name"]}-dlq', fifo), 'fifoQueue': fifo,
            'tags': {**c.tags, **(s.get('dlqTags') or {}), **org_tags(c.xr_namespace, c.xr_name)},
            **{f: s.get('dlq' + f[0].upper() + f[1:], s.get(f)) for f in DLQ_INHERITS},
            'maxMessageSize': s.get('maxMessageSize'), 'kmsMasterKeyId': dlq_kms,
            'sqsManagedSseEnabled': None if dlq_kms else s['dlqSqsManagedSseEnabled']})
        dlq_obs = plain(dlq.observed.status.atProvider) or {}
        dlq_obs['arn'] = dlq_obs.get('arn') or last.get('deadLetterQueueArn')
        dlq_obs['url'] = dlq_obs.get('url') or last.get('deadLetterQueueUrl')

    # Policies name the queues' ARNs: they follow once the queues exist (url wrappers make Crossplane wait too).
    if s['createQueuePolicy'] and arn:
        mr('queue-policy', 'QueuePolicy', {'policy': policy(s, '', arn)}).spec.forProvider.queueUrl = q.status.atProvider.url
    if s['createDlq']:
        if dlq_obs.get('arn'):
            mr('redrive-policy', 'QueueRedrivePolicy', {'redrivePolicy': json.dumps(
                {'deadLetterTargetArn': dlq_obs['arn'], 'maxReceiveCount': 5, **(s.get('redrivePolicy') or {})})}
               ).spec.forProvider.queueUrl = q.status.atProvider.url
            if s['createDlqQueuePolicy']:
                mr('dlq-policy', 'QueuePolicy', {'policy': policy(s, 'dlq', dlq_obs['arn'])}
                   ).spec.forProvider.queueUrl = dlq.status.atProvider.url
        if s['createDlqRedriveAllowPolicy'] and arn:
            mr('dlq-redrive-allow-policy', 'QueueRedriveAllowPolicy', {'redriveAllowPolicy': json.dumps(
                {'redrivePermission': 'byQueue', 'sourceQueueArns': [arn], **(s.get('dlqRedriveAllowPolicy') or {})})}
               ).spec.forProvider.queueUrl = dlq.status.atProvider.url
    else:
        if s.get('redrivePolicy'):
            mr('redrive-policy', 'QueueRedrivePolicy', {'redrivePolicy': json.dumps(s['redrivePolicy'])}
               ).spec.forProvider.queueUrl = q.status.atProvider.url
        if s.get('redriveAllowPolicy'):
            mr('redrive-allow-policy', 'QueueRedriveAllowPolicy', {'redriveAllowPolicy': json.dumps(s['redriveAllowPolicy'])}
               ).spec.forProvider.queueUrl = q.status.atProvider.url

    outputs = {'queueId': url, 'queueArn': arn, 'queueUrl': url, 'queueName': obs.get('name') or (name if arn else None),
               'deadLetterQueueId': dlq_obs.get('url'), 'deadLetterQueueArn': dlq_obs.get('arn'),
               'deadLetterQueueUrl': dlq_obs.get('url'), 'deadLetterQueueName': dlq_obs.get('name')}
    for k, v in outputs.items():
        if v:
            c.status.aws[k] = v

    # the app-facing connection Secret, written once the queue exists. No credentials: apps use their own role.
    c.publish_connection({'QUEUE_NAME': name, 'QUEUE_SEND': url, 'QUEUE_RECEIVE': url, 'QUEUE_URL': url,
                          'QUEUE_ARN': arn, 'QUEUE_REGION': region,
                          'QUEUE_DLQ_RECEIVE': dlq_obs.get('url'), 'QUEUE_DLQ_URL': dlq_obs.get('url'),
                          'QUEUE_DLQ_ARN': dlq_obs.get('arn')}, required=('QUEUE_URL',))
