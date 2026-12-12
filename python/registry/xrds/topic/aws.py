"""AWS rendering for Topic. Mirrors terraform-aws-modules/sns/aws 7.2.0 main.tf, resource by resource.

c.cloud_spec already has Guardrail defaults/locks and the root fields applied. managementPolicies and
providerConfigRef are applied by RegistryComposite afterwards.
"""
import json

from registry.core.base import plain
from registry.xrds.queue.aws import _clean, _docs, _merge, _name, _statement

API = 'sns.aws.m.upbound.io/v1beta1'

# Module variable defaults (camelCased). Never in the schema: Guardrails must see unset as unset.
MODULE_DEFAULTS = {'contentBasedDeduplication': False, 'createTopicPolicy': True, 'enableDefaultTopicPolicy': True,
                   'fifoTopic': False}
FEEDBACK = ('application', 'firehose', 'http', 'lambda', 'sqs')
DEFAULT_ACTIONS = ['sns:Subscribe', 'sns:SetTopicAttributes', 'sns:RemovePermission', 'sns:Publish',
                   'sns:ListSubscriptionsByTopic', 'sns:GetTopicAttributes', 'sns:DeleteTopic', 'sns:AddPermission']
SUBSCRIPTION_FIELDS = ('confirmationTimeoutInMinutes', 'deliveryPolicy', 'endpoint', 'endpointAutoConfirms', 'filterPolicy',
                       'filterPolicyScope', 'protocol', 'rawMessageDelivery', 'redrivePolicy', 'replayPolicy',
                       'subscriptionRoleArn')


def policy(s, arn):
    """The module's aws_iam_policy_document: source documents <- default statement <- statements <- overrides."""
    out = []
    _merge(out, _docs('sourceTopicPolicyDocuments', s.get('sourceTopicPolicyDocuments')))
    if s['enableDefaultTopicPolicy']:
        # the module uses the caller's account; the topic ARN carries the same one
        _merge(out, [{'Sid': 'DefaultStatementID', 'Effect': 'Allow', 'Principal': {'AWS': '*'}, 'Action': DEFAULT_ACTIONS,
                      'Resource': arn, 'Condition': {'StringEquals': {'AWS:SourceAccount': arn.split(':')[4]}}}])
    _merge(out, [_statement(k, v, arn) for k, v in (s.get('topicPolicyStatements') or {}).items()])
    _merge(out, _docs('overrideTopicPolicyDocuments', s.get('overrideTopicPolicyDocuments')))
    return json.dumps({'Version': '2012-10-17', 'Statement': out}, separators=(',', ':'))


def compose(c):
    s = {**MODULE_DEFAULTS, **{k: v for k, v in c.cloud_spec.items() if v is not None}}
    region, fifo = s['region'], s['fifoTopic']
    name = _name(c.effective['name'], fifo)

    def mr(key, kind, for_provider):
        r = c.resources[key](kind, API)
        r.spec.forProvider = _clean({'region': region, **for_provider})
        return r

    feedback = {}
    for f in FEEDBACK:
        fb = s.get(f'{f}Feedback') or {}
        feedback.update({f'{f}FailureFeedbackRoleArn': fb.get('failureRoleArn'),
                         f'{f}SuccessFeedbackRoleArn': fb.get('successRoleArn'),
                         f'{f}SuccessFeedbackSampleRate': fb.get('successSampleRate')})
    topic = mr('topic', 'Topic', {
        'tags': c.tags, 'fifoTopic': fifo, 'contentBasedDeduplication': s['contentBasedDeduplication'],
        **{f: s.get(f) for f in ('deliveryPolicy', 'displayName', 'fifoThroughputScope', 'tracingConfig',
                                  'kmsMasterKeyId', 'maximumMessageSize', 'archivePolicy')},
        'signatureVersion': None if fifo else s.get('signatureVersion'),
        'policy': None if s['createTopicPolicy'] else s.get('topicPolicy'), **feedback})
    topic.metadata.annotations['crossplane.io/external-name'] = name
    obs = plain(topic.observed.status.atProvider) or {}
    last = c.observed_status.get('aws') or {}  # a live topic's ARN, should the provider briefly not report it
    arn = obs.get('arn') or last.get('topicArn')

    # The policy and subscriptions name the topic's ARN: they follow once the topic exists.
    subs = {}
    if arn:
        if s['createTopicPolicy']:
            mr('topic-policy', 'TopicPolicy', {'arn': arn, 'policy': policy(s, arn)})
        for key, sub in (s.get('subscriptions') or {}).items():
            r = mr(f'subscription-{key}', 'TopicSubscription', {'topicArn': arn, **{f: sub.get(f) for f in SUBSCRIPTION_FIELDS}})
            subs[key] = plain(r.observed.status.atProvider) or {}
    outputs = {'topicArn': arn, 'topicId': obs.get('id') or last.get('topicId'),
               'topicName': name if arn else None, 'topicOwner': obs.get('owner') or last.get('topicOwner'),
               'topicBeginningArchiveTime': obs.get('beginningArchiveTime'),
               'subscriptions': {k: {'arn': o['arn'], 'pendingConfirmation': o.get('pendingConfirmation')}
                                 for k, o in subs.items() if o.get('arn')} or None}
    for k, v in outputs.items():
        if v:
            c.status.aws[k] = v

    # the app-facing connection Secret, written once the topic exists. No credentials: apps use their own role.
    c.publish_connection({'TOPIC_NAME': name, 'TOPIC_PUBLISH': arn, 'TOPIC_ARN': arn, 'TOPIC_REGION': region},
                         required=('TOPIC_PUBLISH',))
