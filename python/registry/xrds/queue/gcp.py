"""GCP rendering for Queue. Mirrors terraform-google-modules/pubsub/google 8.9.1 main.tf, plus the Queue's own
default pull subscription named spec.name (spec.gcp.subscription) and, with createDeadLetterTopic, a <name>-dlq
topic and pull subscription it dead-letters to.

c.cloud_spec already has Guardrail defaults/locks and the root fields applied. managementPolicies and
providerConfigRef are applied by RegistryComposite afterwards.
"""
import re

from registry.core.base import plain
from registry.core.tags import RESERVED, org_tags

API = 'pubsub.gcp.m.upbound.io/v1beta1'
CLOUDPLATFORM = 'cloudplatform.gcp.m.upbound.io/v1beta1'

# Module variable defaults (camelCased). Never in the schema: Guardrails must see unset as unset.
MODULE_DEFAULTS = {'grantBigqueryProjectRoles': True, 'grantCloudStorageProjectRoles': True, 'grantTokenCreator': True}
DEFAULT_ACK_DEADLINE = 10  # module local.default_ack_deadline_seconds
# The Queue's own subscriptions never expire (GCP's default deletes one idle for 31 days, with its backlog).
QUEUE_SUBSCRIPTION_DEFAULTS = {'expirationPolicy': ''}
TOPIC_NAME = re.compile(r'^[A-Za-z][-A-Za-z0-9_.~+%]{2,254}$')


def _clean(d):
    """Drop None and empty dicts recursively (TF null / absent block)."""
    if isinstance(d, dict):
        out = {k: _clean(v) for k, v in d.items() if v is not None}
        return {k: v for k, v in out.items() if v != {}}
    return d


def _subscription(sub: dict, kind: str) -> dict:
    """forProvider of one module subscription entry (pull / push / bigquery / cloudStorage)."""
    fp = {
        'ackDeadlineSeconds': sub.get('ackDeadlineSeconds', DEFAULT_ACK_DEADLINE),
        'messageRetentionDuration': sub.get('messageRetentionDuration'),
        'retainAckedMessages': sub.get('retainAckedMessages'), 'filter': sub.get('filter'),
        'enableMessageOrdering': sub.get('enableMessageOrdering'),
        'expirationPolicy': {'ttl': sub['expirationPolicy']} if sub.get('expirationPolicy') is not None else None,
    }
    if sub.get('deadLetterTopic') is not None:
        attempts = sub.get('maxDeliveryAttempts', None if kind == 'push' else 5)
        fp['deadLetterPolicy'] = {'deadLetterTopic': sub['deadLetterTopic'], 'maxDeliveryAttempts': attempts}
    if sub.get('maximumBackoff') is not None or sub.get('minimumBackoff') is not None:
        fp['retryPolicy'] = {'maximumBackoff': sub.get('maximumBackoff'), 'minimumBackoff': sub.get('minimumBackoff')}
    if kind == 'pull':
        fp['enableExactlyOnceDelivery'] = sub.get('enableExactlyOnceDelivery')
    elif kind == 'push':
        fp['pushConfig'] = {
            'pushEndpoint': sub.get('pushEndpoint'),
            # shortcut: the module derives this from minimum_backoff (a bug); we take the entry's x-goog-version, else v1
            'attributes': {'x-goog-version': sub.get('x-goog-version') or 'v1'},
            'oidcToken': {'serviceAccountEmail': sub['oidcServiceAccountEmail'], 'audience': sub.get('audience') or ''}
            if sub.get('oidcServiceAccountEmail') is not None else None,
            'noWrapper': {'writeMetadata': bool(sub.get('writeMetadata'))} if sub.get('noWrapper') is True else None}
    elif kind == 'bigquery':
        fp['bigqueryConfig'] = {
            'table': sub['table'], 'useTopicSchema': bool(sub.get('useTopicSchema')),
            'useTableSchema': bool(sub.get('useTableSchema')), 'writeMetadata': bool(sub.get('writeMetadata')),
            'dropUnknownFields': bool(sub.get('dropUnknownFields')), 'serviceAccountEmail': sub.get('serviceAccountEmail')}
    else:
        fp['cloudStorageConfig'] = {
            'bucket': sub['bucket'], 'filenamePrefix': sub.get('filenamePrefix'),
            'filenameSuffix': sub.get('filenameSuffix'), 'filenameDatetimeFormat': sub.get('filenameDatetimeFormat'),
            'maxDuration': sub.get('maxDuration'),
            'maxBytes': None if sub.get('maxBytes') is None else int(sub['maxBytes']),
            'maxMessages': None if sub.get('maxMessages') is None else int(sub['maxMessages']),
            'avroConfig': {'writeMetadata': sub.get('writeMetadata'), 'useTopicSchema': sub.get('useTopicSchema')}
            if sub.get('outputFormat') == 'avro' else None}
    return fp


def _labels(c, extra, field):
    bad = sorted(k for k in extra or {} if k in RESERVED)
    if bad:
        raise ValueError(f'gcp.{field}: {", ".join(bad)} are platform labels and cannot be set')
    return {**c.tags, **(extra or {}), **org_tags(c.xr_namespace, c.xr_name)}


def compose(c):
    s = {**MODULE_DEFAULTS, **{k: v for k, v in c.cloud_spec.items() if v is not None}}
    name = c.effective['name']
    if not TOPIC_NAME.match(name):
        raise ValueError(f'spec.name {name!r}: Pub/Sub names start with a letter')
    project = c.setting('gcpProject')
    topic_labels = _labels(c, s.get('topicLabels'), 'topicLabels')
    sub_labels = _labels(c, s.get('subscriptionLabels'), 'subscriptionLabels')

    def mr(key, kind, for_provider, external=None, api=API):
        r = c.resources[key](kind, api)
        r.spec.forProvider = _clean({'project': project, **for_provider})
        if external:
            r.metadata.annotations['crossplane.io/external-name'] = external
        return r

    schema = s.get('schema')
    if schema:
        sr = mr('schema', 'Schema', {'type': schema['type'], 'definition': schema['definition']}, schema['name'])
    storage = s.get('messageStoragePolicy') or {}
    regions = storage.get('allowedPersistenceRegions', storage.get('allowed_persistence_regions'))
    topic = mr('topic', 'Topic', {
        'labels': topic_labels, 'kmsKeyName': s.get('topicKmsKeyName'),
        'messageRetentionDuration': s.get('topicMessageRetentionDuration'),
        'messageStoragePolicy': {'allowedPersistenceRegions': regions} if regions is not None else None}, name)
    if schema:
        topic.spec.forProvider.schemaSettings.schema = sr.status.atProvider.id
        if schema.get('encoding') is not None:
            topic.spec.forProvider.schemaSettings.encoding = schema['encoding']

    def subscription(key, sub_name, sub, kind, on):
        r = mr(key, 'Subscription', {**_subscription(sub, kind), 'labels': sub_labels}, sub_name)
        r.spec.forProvider.topic = on.status.atProvider.id  # unknown until the topic exists: Crossplane waits
        return r

    default = {**QUEUE_SUBSCRIPTION_DEFAULTS, **(s.get('subscription') or {})}
    dlq_sub = None
    if s.get('createDeadLetterTopic'):
        dlq_topic = mr('dlq-topic', 'Topic', {'labels': topic_labels, 'kmsKeyName': s.get('topicKmsKeyName')}, f'{name}-dlq')
        dlq_sub = subscription('dlq-subscription', f'{name}-dlq', dict(QUEUE_SUBSCRIPTION_DEFAULTS), 'pull', dlq_topic)
        if default.get('deadLetterTopic') is None:
            # by id, not wrapper: a wrapper would leave a live subscription out until the new topic exists (= delete it)
            owner = project or (plain(topic.observed.status.atProvider.project))
            if owner:
                default['deadLetterTopic'] = f'projects/{owner}/topics/{name}-dlq'
            else:
                default = None  # first creation without gcpProject: wait for the topic to report its project
    entries = [('subscription', name, default, 'pull')] if default is not None else []
    for kind, field in (('pull', 'pullSubscriptions'), ('push', 'pushSubscriptions'),
                        ('bigquery', 'bigquerySubscriptions'), ('storage', 'cloudStorageSubscriptions')):
        entries += [(f'{kind}-{x["name"]}', x['name'], x, kind) for x in s.get(field) or []]
    subs = {key: (subscription(key, n, sub, kind, topic), sub, kind) for key, n, sub, kind in entries}

    _iam(c, s, mr, project, subs)

    t_obs = plain(topic.observed.status.atProvider) or {}
    ids = {k: (plain(r.observed.status.atProvider) or {}).get('id') for k, (r, _, _) in subs.items()}
    paths = [i for i in ids.values() if i]
    outputs = {'topic': name if t_obs.get('id') else None, 'id': t_obs.get('id'),
               'uri': f'pubsub.googleapis.com/{t_obs["id"]}' if t_obs.get('id') else None,
               'subscriptionNames': [p.rsplit('/', 1)[1] for p in paths] or None, 'subscriptionPaths': paths or None}
    for k, v in outputs.items():
        if v:
            c.status.gcp[k] = v

    sub_id = ids.get('subscription')
    dlq_receive = (plain(dlq_sub.observed.status.atProvider) or {}).get('id') if dlq_sub else None
    c.publish_connection({'QUEUE_NAME': name, 'QUEUE_SEND': t_obs.get('id'), 'QUEUE_RECEIVE': sub_id,
                          'QUEUE_TOPIC': t_obs.get('id'), 'QUEUE_SUBSCRIPTION': sub_id,
                          'QUEUE_PROJECT': t_obs.get('project') or project, 'QUEUE_DLQ_RECEIVE': dlq_receive},
                         required=('QUEUE_RECEIVE',))


def _iam(c, s, mr, project, subs):
    """The module's IAM bindings for the Pub/Sub service agent and pull-subscription service accounts."""
    with_dlq = [(k, r, sub) for k, (r, sub, kind) in subs.items() if kind != 'storage' and sub.get('deadLetterTopic')]
    kinds = {kind for _, _, kind in subs.values()}
    roles = (['roles/iam.serviceAccountTokenCreator'] if s['grantTokenCreator'] else []) \
        + (['roles/bigquery.metadataViewer', 'roles/bigquery.dataEditor']
           if s['grantBigqueryProjectRoles'] and 'bigquery' in kinds else []) \
        + (['roles/storage.admin'] if s['grantCloudStorageProjectRoles'] and 'storage' in kinds else [])
    if roles or with_dlq:
        agent = s.get('pubsubSvcAccountEmail')
        if not agent:
            number = c.setting('gcpProjectNumber')
            if not number:
                raise ValueError('the Pub/Sub service agent needs gcp.pubsubSvcAccountEmail or the registry setting '
                                 'gcpProjectNumber (chart value gcp.projectNumber) for its IAM bindings '
                                 f'({", ".join(roles) or "dead-letter topic"})')
            agent = f'service-{number}@gcp-sa-pubsub.iam.gserviceaccount.com'
        member = f'serviceAccount:{agent}'
        if not project:
            raise ValueError('project IAM bindings need the registry setting gcpProject (chart value gcp.project)')
        for role in roles:
            mr(f'iam-{role.split("/")[1].split(".")[-1].lower()}', 'ProjectIAMMember',
               {'role': role, 'member': member}, api=CLOUDPLATFORM)
        for key, r, sub in with_dlq:
            mr(f'{key}-dlq-publisher', 'TopicIAMMember',
               {'topic': sub['deadLetterTopic'], 'role': 'roles/pubsub.publisher', 'member': member})
            mr(f'{key}-dlq-subscriber', 'SubscriptionIAMMember',
               {'role': 'roles/pubsub.subscriber', 'member': member}).spec.forProvider.subscription = r.status.atProvider.id
    for key, (r, sub, kind) in subs.items():
        if kind == 'pull' and sub.get('serviceAccount'):
            for role in ('subscriber', 'viewer'):
                mr(f'{key}-sa-{role}', 'SubscriptionIAMMember',
                   {'role': f'roles/pubsub.{role}', 'member': f'serviceAccount:{sub["serviceAccount"]}'}
                   ).spec.forProvider.subscription = r.status.atProvider.id
