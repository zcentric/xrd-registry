"""GCP rendering for Queue: the pubsub module (registry.xrds.topic.gcp.render, shared with Topic) plus the Queue's own
default pull subscription named spec.name (spec.gcp.subscription) and, with createDeadLetterTopic, a <name>-dlq
topic and pull subscription it dead-letters to.

c.cloud_spec already has Guardrail defaults/locks and the root fields applied. managementPolicies and
providerConfigRef are applied by RegistryComposite afterwards.
"""
from registry.core.base import plain
from registry.xrds.topic.gcp import MODULE_DEFAULTS, render

# The Queue's own subscriptions never expire (GCP's default deletes one idle for 31 days, with its backlog).
QUEUE_SUBSCRIPTION_DEFAULTS = {'expirationPolicy': ''}


def compose(c):
    s = {**MODULE_DEFAULTS, **{k: v for k, v in c.cloud_spec.items() if v is not None}}
    name = c.effective['name']
    dlq = {}

    def own(mr, topic, subscription, topic_labels, project):
        default = {**QUEUE_SUBSCRIPTION_DEFAULTS, **(s.get('subscription') or {})}
        if s.get('createDeadLetterTopic'):
            dlq_topic = mr('dlq-topic', 'Topic', {'labels': topic_labels, 'kmsKeyName': s.get('topicKmsKeyName')}, f'{name}-dlq')
            dlq['sub'] = subscription('dlq-subscription', f'{name}-dlq', dict(QUEUE_SUBSCRIPTION_DEFAULTS), 'pull', dlq_topic)
            if default.get('deadLetterTopic') is None:
                # by id, not wrapper: a wrapper would leave a live subscription out until the new topic exists (= delete it)
                owner = project or (plain(topic.observed.status.atProvider.project))
                if owner:
                    default['deadLetterTopic'] = f'projects/{owner}/topics/{name}-dlq'
                else:
                    return []  # first creation without gcpProject: wait for the topic to report its project
        return [('subscription', name, default, 'pull')]

    t_obs, ids, project = render(c, s, own)
    sub_id = ids.get('subscription')
    dlq_receive = (plain(dlq['sub'].observed.status.atProvider) or {}).get('id') if dlq else None
    c.publish_connection({'QUEUE_NAME': name, 'QUEUE_SEND': t_obs.get('id'), 'QUEUE_RECEIVE': sub_id,
                          'QUEUE_TOPIC': t_obs.get('id'), 'QUEUE_SUBSCRIPTION': sub_id,
                          'QUEUE_PROJECT': project, 'QUEUE_DLQ_RECEIVE': dlq_receive},
                         required=('QUEUE_RECEIVE',))
