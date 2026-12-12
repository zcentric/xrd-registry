"""AWS rendering for Bucket. Mirrors terraform-aws-modules/s3-bucket/aws 5.18.0 main.tf, resource by resource.

c.cloud_spec already has Guardrail defaults/locks applied. managementPolicies and
providerConfigRef are applied by RegistryComposite afterwards.
"""
import json

from registry.core.base import plain

from . import policy

API = 's3.aws.m.upbound.io/v1beta1'

# Module variable defaults (camelCased). Never in the schema: Guardrails must see unset as unset.
MODULE_DEFAULTS = {
    'analyticsSelfSourceDestination': False, 'attachAccessLogDeliveryPolicy': False,
    'attachAnalyticsDestinationPolicy': False, 'attachCloudtrailLogDeliveryPolicy': False,
    'attachDenyIncorrectEncryptionHeaders': False, 'attachDenyIncorrectKmsKeySse': False,
    'attachDenyInsecureTransportPolicy': False, 'attachDenySsecEncryptedObjectUploads': False,
    'attachDenyUnencryptedObjectUploads': False, 'attachElbLogDeliveryPolicy': False,
    'attachInventoryDestinationPolicy': False, 'attachLbLogDeliveryPolicy': False, 'attachPolicy': False,
    'attachPublicPolicy': True, 'attachRequireLatestTlsPolicy': False, 'attachWafLogDeliveryPolicy': False,
    'blockPublicAcls': True, 'blockPublicPolicy': True, 'controlObjectOwnership': False,
    'ignorePublicAcls': True, 'inventorySelfSourceDestination': False, 'isDirectoryBucket': False,
    'objectLockEnabled': False, 'objectOwnership': 'BucketOwnerEnforced', 'restrictPublicBuckets': True,
    'skipDestroyPublicAccessBlock': True, 'type': 'Directory',
}
# modules/notification defaults, under aws.notification.
NOTIFICATION_DEFAULTS = {'createLambdaPermission': True, 'createSnsPolicy': True, 'createSqsPolicy': True}


def _clean(d):
    """Drop None values recursively (TF null = attribute not set)."""
    if isinstance(d, dict):
        return {k: _clean(v) for k, v in d.items() if v is not None}
    if isinstance(d, list):
        return [_clean(v) for v in d]
    return d


def _status(value, default=None):
    """Module's try(tobool(x) ? "Enabled" : "Disabled", title(lower(x))) normalisation."""
    if value is None:
        return default
    if isinstance(value, bool) or str(value).lower() in ('true', 'false'):
        return 'Enabled' if str(value).lower() == 'true' else 'Disabled'
    return str(value).lower().title()


def _filter_tags(f):
    return f.get('tags') if f.get('tags') is not None else f.get('tag')


def _filter(f, keys):
    """The module's three filter shapes: none/empty -> {}, one condition -> flat, more -> and{}."""
    if f is None:
        return None
    tags = _filter_tags(f) or {}
    set_keys = [k for k in keys if f.get(k) is not None] + (['tags'] if _filter_tags(f) is not None else [])
    n = max(len(set_keys), len(tags))
    if n == 0:
        return {}
    if n == 1:
        out = {k: f.get(k) for k in keys}
        if tags:
            out['tag'] = [{'key': k, 'value': v} for k, v in tags.items()]
        return _clean(out)
    return {'and': _clean({**{k: f.get(k) for k in keys}, 'tags': _filter_tags(f)})}


def _lifecycle_rule(r):
    enabled = r.get('enabled')
    rule = {
        'id': r.get('id'),
        'status': ('Enabled' if enabled else 'Disabled') if enabled is not None else _status(r.get('status')),
        'prefix': r.get('prefix'),
    }
    if r.get('abortIncompleteMultipartUploadDays') is not None:
        rule['abortIncompleteMultipartUpload'] = [{'daysAfterInitiation': r['abortIncompleteMultipartUploadDays']}]
    if r.get('expiration') is not None:
        rule['expiration'] = [r['expiration']]
    if r.get('transition'):
        rule['transition'] = r['transition']
    nve = r.get('noncurrentVersionExpiration')
    if nve is not None:
        rule['noncurrentVersionExpiration'] = [{
            'newerNoncurrentVersions': nve.get('newerNoncurrentVersions'),
            'noncurrentDays': nve['days'] if nve.get('days') is not None else nve.get('noncurrentDays')}]
    if r.get('noncurrentVersionTransition'):
        rule['noncurrentVersionTransition'] = [{
            'newerNoncurrentVersions': t.get('newerNoncurrentVersions'),
            'noncurrentDays': t['days'] if t.get('days') is not None else t.get('noncurrentDays'),
            'storageClass': t.get('storageClass')} for t in r['noncurrentVersionTransition']]
    f = _filter(r.get('filter'), ('objectSizeGreaterThan', 'objectSizeLessThan', 'prefix'))
    # module: a null filter renders an empty filter block (the provider requires one)
    rule['filter'] = [f if f is not None else {}]
    return _clean(rule)


def _replication_rule(r):
    d = r.get('destination') or {}
    dest = {
        'bucket': d.get('bucket'), 'storageClass': d.get('storageClass'),
        'account': d.get('accountId') if d.get('accountId') is not None else d.get('account'),
    }
    if d.get('accessControlTranslation') is not None:
        dest['accessControlTranslation'] = {'owner': str(d['accessControlTranslation'].get('owner', '')).lower().title()}
    kms = (d.get('encryptionConfiguration') or {}).get('replicaKmsKeyId') or d.get('replicaKmsKeyId')
    if kms:
        dest['encryptionConfiguration'] = {'replicaKmsKeyId': kms}
    if d.get('replicationTime') is not None:
        rt = d['replicationTime']
        dest['replicationTime'] = {'status': _status(rt.get('status'), 'Disabled')}
        if rt.get('minutes') is not None:
            dest['replicationTime']['time'] = {'minutes': rt['minutes']}
    if d.get('metrics') is not None:
        m = d['metrics']
        dest['metrics'] = {'status': _status(m.get('status'), 'Disabled')}
        if m.get('minutes') is not None:
            dest['metrics']['eventThreshold'] = {'minutes': m['minutes']}
    rule = {'id': r.get('id'), 'priority': r.get('priority'), 'prefix': r.get('prefix'),
            'status': _status(r.get('status'), 'Enabled'), 'destination': dest}
    dmr = r.get('deleteMarkerReplicationStatus') or r.get('deleteMarkerReplication')
    if dmr:
        rule['deleteMarkerReplication'] = {'status': _status(dmr)}
    eor = r.get('existingObjectReplicationStatus') or r.get('existingObjectReplication')
    if eor:
        rule['existingObjectReplication'] = {'status': _status(eor)}
    ssc = r.get('sourceSelectionCriteria')
    if ssc is not None:
        crit = {}
        for key in ('replicaModifications', 'sseKmsEncryptedObjects'):
            v = ssc.get(key)
            val = None if v is None else (v.get('enabled') if v.get('enabled') is not None else v.get('status'))
            if val not in (None, ''):
                crit[key] = {'status': _status(val, 'Disabled')}
        rule['sourceSelectionCriteria'] = crit
    f = _filter(r.get('filter'), ('prefix',))
    if f is not None:
        rule['filter'] = f
    return _clean(rule)


def _queue_url(queue_arn):
    """The module's queue_id fallback: the SQS URL built from the queue ARN."""
    parts = queue_arn.split(':')
    if len(parts) != 6 or parts[2] != 'sqs':
        raise ValueError(f'aws.notification.sqsNotifications: {queue_arn!r} is not an SQS queue ARN')
    return f'https://sqs.{parts[3]}.amazonaws.com/{parts[4]}/{parts[5]}'


def _allow_bucket(sid, action, target, bucket_arn):
    return json.dumps({'Version': '2012-10-17', 'Statement': [policy._stmt(
        sid, 'Allow', action, target, {'Service': 's3.amazonaws.com'}, [('ArnEquals', 'aws:SourceArn', [bucket_arn])])]},
        separators=(',', ':'))


def _notifications(c, s, mr, region, bucket_arn, directory):
    """modules/notification: the BucketNotification and, per target, the policy that lets this bucket deliver."""
    n = {**NOTIFICATION_DEFAULTS, **{k: v for k, v in (s.get('notification') or {}).items() if v is not None}}
    sqs, sns, lam = (n.get(k) or {} for k in ('sqsNotifications', 'snsNotifications', 'lambdaNotifications'))
    if not (sqs or sns or lam or n.get('eventbridge') is not None):
        return
    if directory:
        raise ValueError('aws.notification: directory buckets have no event notifications')
    targets = []  # S3 checks it may deliver when the configuration is written: targets' policies go first
    for key, v in sqs.items() if n['createSqsPolicy'] else ():
        r = c.resources[f'notification-sqs-{key}']('QueuePolicy', 'sqs.aws.m.upbound.io/v1beta1')
        r.spec.forProvider = {'region': region, 'queueUrl': v.get('queueId') or _queue_url(v['queueArn']),
                              'policy': _allow_bucket('AllowSQSS3BucketNotification', 'sqs:SendMessage', v['queueArn'], bucket_arn)}
        targets.append(r)
    for key, v in sns.items() if n['createSnsPolicy'] else ():
        r = c.resources[f'notification-sns-{key}']('TopicPolicy', 'sns.aws.m.upbound.io/v1beta1')
        r.spec.forProvider = {'region': region, 'arn': v['topicArn'],
                              'policy': _allow_bucket('AllowSNSS3BucketNotification', 'sns:Publish', v['topicArn'], bucket_arn)}
        targets.append(r)
    for key, v in lam.items() if n['createLambdaPermission'] else ():
        r = c.resources[f'notification-lambda-{key}']('Permission', 'lambda.aws.m.upbound.io/v1beta1')
        # module passes function_name, which may be null (then TF fails); Lambda takes the ARN as a name too
        r.spec.forProvider = _clean({
            'region': region, 'statementIdPrefix': 'AllowLambdaS3BucketNotification-', 'action': 'lambda:InvokeFunction',
            'functionName': v.get('functionName') or v['functionArn'], 'qualifier': v.get('qualifier'),
            'principal': 's3.amazonaws.com', 'sourceArn': bucket_arn, 'sourceAccount': v.get('sourceAccount')})
        targets.append(r)

    live = 'notification' in c.request.observed.resources
    if not live and not all(plain(t.observed.status.atProvider.id) for t in targets):
        return  # first write waits for the targets' policies; a live configuration is never dropped

    def entries(m, arn_key, arn_field):
        return [_clean({'id': v.get('id') or key, arn_field: v[arn_key], 'events': v['events'],
                        'filterPrefix': v.get('filterPrefix'), 'filterSuffix': v.get('filterSuffix')})
                for key, v in m.items()]
    mr('notification', 'BucketNotification', {
        'eventbridge': n.get('eventbridge'),
        'queue': entries(sqs, 'queueArn', 'queueArn') or None,
        'topic': entries(sns, 'topicArn', 'topicArn') or None,
        'lambdaFunction': entries(lam, 'functionArn', 'lambdaFunctionArn') or None}, owner_field=False)


def compose(c):
    s = {**MODULE_DEFAULTS, **{k: v for k, v in c.cloud_spec.items() if v is not None}}
    region = s['region']
    name = c.effective['name']
    directory = s['isDirectoryBucket']
    account = c.setting('awsAccountId') or None
    partition = c.setting('awsPartition') or 'aws'
    owner = s.get('expectedBucketOwner')

    def mr(key, kind, for_provider, owner_field=True, bucket=None):
        r = c.resources[key](kind, API)
        fp = {'region': region, **for_provider}
        if owner_field and owner:
            fp['expectedBucketOwner'] = owner
        if bucket:
            fp['bucket'] = bucket
        r.spec.forProvider = _clean(fp)
        if not bucket:
            r.spec.forProvider.bucket = bucket_id  # unknown until the bucket exists: Crossplane waits
        return r

    if directory:
        bucket_name = f"{name}--{s['availabilityZoneId']}--x-s3"
        if not account:
            raise ValueError('aws.isDirectoryBucket needs the registry AWS account id (chart value aws.accountId) to build the bucket ARN')
        arn = f'arn:{partition}:s3express:{region}:{account}:bucket/{bucket_name}'
        b = c.resources.bucket('DirectoryBucket', API)
        b.spec.forProvider = _clean({
            'region': region, 'dataRedundancy': s.get('dataRedundancy'), 'type': s['type'], 'tags': c.tags,
            'forceDestroy': c.deletion_policy == 'Force',
            'location': [{'name': s['availabilityZoneId'], 'type': s.get('locationType')}]})
    else:
        bucket_name = name
        arn = f'arn:{partition}:s3:::{bucket_name}'
        b = c.resources.bucket('Bucket', API)
        b.spec.forProvider = _clean({
            'region': region, 'bucketNamespace': s.get('bucketNamespace'), 'tags': c.tags,
            'objectLockEnabled': s['objectLockEnabled'], 'forceDestroy': c.deletion_policy == 'Force'})
    b.metadata.annotations['crossplane.io/external-name'] = bucket_name
    bucket_id = b.status.atProvider.id
    if not directory:
        # The platform IAM policy scopes S3 by the bucket's managed-by tag, which S3 evaluates only with
        # ABAC on (directory buckets always have it): turn it on, and make every other setting wait for it.
        abac = mr('abac', 'BucketAbac', {'abacStatus': {'status': 'Enabled'}})
        bucket_id = abac.status.atProvider.bucket

    # --- resources that also apply to directory buckets ---------------------------------------
    sse = (s.get('serverSideEncryptionConfiguration') or {}).get('rule')
    if sse is not None:
        mr('sse', 'BucketServerSideEncryptionConfiguration', {'rule': [sse]})
    if s.get('lifecycleRule'):
        mr('lifecycle', 'BucketLifecycleConfiguration', {
            'transitionDefaultMinimumObjectSize': s.get('transitionDefaultMinimumObjectSize'),
            'rule': [_lifecycle_rule(r) for r in s['lifecycleRule']]})
    for i, m in enumerate(s.get('metricConfiguration') or []):
        f = m.get('filter')
        if f is not None and directory:
            f = {**f, 'tags': None}
        mr(f'metric-{i}', 'BucketMetric', {'name': m.get('name'), 'filter': f}, owner_field=False)
    for key, inv in (s.get('inventoryConfiguration') or {}).items():
        dest = inv.get('destination') or {}
        enc = dest.get('encryption')
        encryption = None
        if enc is not None:
            encryption = ({'sseKms': {'keyId': enc.get('kmsKeyId')}} if enc.get('encryptionType') == 'sse_kms'
                          else {'sseS3': {}} if enc.get('encryptionType') == 'sse_s3' else {})
        mr(f'inventory-{key}', 'BucketInventory', {
            'name': key, 'includedObjectVersions': inv.get('includedObjectVersions'),
            'enabled': inv.get('enabled'), 'optionalFields': inv.get('optionalFields'),
            'schedule': {'frequency': inv.get('frequency')},
            'filter': inv.get('filter'),
            'destination': {'bucket': {
                'bucketArn': dest.get('bucketArn') or (None if directory else arn),
                'format': dest.get('format'), 'accountId': dest.get('accountId'),
                'prefix': dest.get('prefix'), 'encryption': encryption}}}, owner_field=False, bucket=inv.get('bucket'))

    # --- general-purpose bucket only ----------------------------------------------------------
    if not directory:
        if s.get('logging') is not None:
            lg = s['logging']
            fp = {'targetBucket': lg.get('targetBucket'), 'targetPrefix': lg.get('targetPrefix')}
            fmt = lg.get('targetObjectKeyFormat')
            if fmt is not None:
                out = {}
                if fmt.get('partitionedPrefix') is not None:
                    out['partitionedPrefix'] = fmt['partitionedPrefix']
                if fmt.get('partitionedPrefix') is None or fmt.get('simplePrefix') is not None:
                    out['simplePrefix'] = {}
                fp['targetObjectKeyFormat'] = out
            mr('logging', 'BucketLogging', fp, owner_field=False)

        acl = s.get('acl')
        grants = s.get('grant') or []
        if (acl is not None and acl != 'null') or grants:
            fp = {'acl': None if acl == 'null' else acl}
            if grants:
                owner_id = (s.get('owner') or {}).get('id')
                if not owner_id:
                    raise ValueError('aws.grant needs aws.owner.id (the canonical user id of the bucket owner)')
                fp['accessControlPolicy'] = {
                    'grant': [{'permission': g.get('permission'),
                               'grantee': {'type': g.get('type'), 'id': g.get('id'), 'uri': g.get('uri'),
                                           'emailAddress': g.get('email')}} for g in grants],
                    'owner': {'id': owner_id, 'displayName': (s.get('owner') or {}).get('display_name')
                              or (s.get('owner') or {}).get('displayName')}}
            mr('acl', 'BucketACL', fp)

        web = s.get('website') or {}
        if any(web.get(k) is not None for k in ('indexDocument', 'errorDocument', 'redirectAllRequestsTo', 'routingRules')):
            w = mr('website', 'BucketWebsiteConfiguration', {
                'indexDocument': {'suffix': web['indexDocument']} if web.get('indexDocument') is not None else None,
                'errorDocument': {'key': web['errorDocument']} if web.get('errorDocument') is not None else None,
                'redirectAllRequestsTo': web.get('redirectAllRequestsTo'),
                'routingRule': [{'condition': rr.get('condition'), 'redirect': rr.get('redirect') or {}}
                                for rr in web.get('routingRules') or []] or None})
            if w.observed.status.atProvider.websiteEndpoint:
                c.status.websiteEndpoint = w.observed.status.atProvider.websiteEndpoint

        v = s.get('versioning') or {}
        if v:
            if v.get('enabled') is not None:
                status = _status(v['enabled']).replace('Disabled', 'Suspended')
            else:
                status = _status(v.get('status'), 'Enabled').replace('Disabled', 'Suspended')
            mfa_delete = v.get('mfa_delete', v.get('mfaDelete'))
            mr('versioning', 'BucketVersioning', {
                'mfa': v.get('mfa'),
                'versioningConfiguration': {'status': status, 'mfaDelete': _status(mfa_delete)}})

        if s.get('accelerationStatus') is not None:
            mr('accelerate', 'BucketAccelerateConfiguration', {'status': str(s['accelerationStatus']).lower().title()})
        if s.get('requestPayer') is not None:
            mr('request-payment', 'BucketRequestPaymentConfiguration',
               {'payer': 'Requester' if str(s['requestPayer']).lower() == 'requester' else 'BucketOwner'})
        if s.get('corsRule'):
            mr('cors', 'BucketCorsConfiguration', {'corsRule': s['corsRule']})

        ret = ((s.get('objectLockConfiguration') or {}).get('rule') or {}).get('defaultRetention')
        if s['objectLockEnabled'] and ret is not None:
            mr('object-lock', 'BucketObjectLockConfiguration', {
                'token': s['objectLockConfiguration'].get('token'),
                'rule': {'defaultRetention': ret}})

        rc = s.get('replicationConfiguration') or {}
        rules = rc.get('rule') if rc.get('rule') is not None else rc.get('rules')
        if rules is not None:
            mr('replication', 'BucketReplicationConfiguration',
               {'role': rc.get('role'), 'rule': [_replication_rule(r) for r in rules]}, owner_field=False)

        if s['attachPublicPolicy']:
            mr('public-access-block', 'BucketPublicAccessBlock', {
                'blockPublicAcls': s['blockPublicAcls'], 'blockPublicPolicy': s['blockPublicPolicy'],
                'ignorePublicAcls': s['ignorePublicAcls'], 'restrictPublicBuckets': s['restrictPublicBuckets'],
                'skipDestroy': s['skipDestroyPublicAccessBlock']}, owner_field=False)
        if s['controlObjectOwnership']:
            mr('ownership-controls', 'BucketOwnershipControls',
               {'rule': {'objectOwnership': s['objectOwnership']}}, owner_field=False)

        for key, t in (s.get('intelligentTiering') or {}).items():
            mr(f'intelligent-tiering-{key}', 'BucketIntelligentTieringConfiguration', {
                'name': key, 'status': _status(t.get('status')), 'filter': t.get('filter'),
                'tiering': [{'accessTier': tier, 'days': (cfg or {}).get('days')}
                            for tier, cfg in (t.get('tiering') or {}).items()]}, owner_field=False)

        for key, a in (s.get('analyticsConfiguration') or {}).items():
            sca = a.get('storageClassAnalysis')
            fp = {'name': key, 'filter': a.get('filter')}
            if sca is not None:
                acct = sca.get('destinationAccountId') or account
                if not acct:
                    raise ValueError(f'aws.analyticsConfiguration.{key}: set storageClassAnalysis.destinationAccountId '
                                     'or the registry AWS account id (chart value aws.accountId)')
                fp['storageClassAnalysis'] = {'dataExport': {
                    'outputSchemaVersion': sca.get('outputSchemaVersion'),
                    'destination': {'s3BucketDestination': {
                        'bucketArn': sca.get('destinationBucketArn') or arn, 'bucketAccountId': acct,
                        'format': sca.get('exportFormat') or 'CSV', 'prefix': sca.get('exportPrefix')}}}}
            mr(f'analytics-{key}', 'BucketAnalyticsConfiguration', fp, owner_field=False)

        needs_account = (s['attachWafLogDeliveryPolicy']
                         or (s['attachInventoryDestinationPolicy'] and s['inventorySelfSourceDestination'])
                         or (s['attachAnalyticsDestinationPolicy'] and s['analyticsSelfSourceDestination']))
        if needs_account and not account:
            raise ValueError('this bucket policy needs the registry AWS account id (chart value aws.accountId)')

    if policy.wanted(s):
        mr('policy', 'BucketPolicy', {'policy': policy.build(s, arn, bucket_name, account, partition, region, directory)},
           owner_field=False)

    _notifications(c, s, mr, region, arn, directory)

    obs = b.observed.status.atProvider
    for field in ('arn', 'bucketDomainName', 'bucketRegionalDomainName'):
        if obs[field]:
            c.status[field] = obs[field]

    # the app-facing connection Secret, written once the bucket exists. No credentials: apps use their own role.
    c.publish_connection({'BUCKET_NAME': bucket_name, 'BUCKET_REGION': region,
                          'BUCKET_ARN': plain(obs.arn) and arn, 'BUCKET_URL': f's3://{bucket_name}',
                          'BUCKET_ENDPOINT': plain(obs.bucketRegionalDomainName)}, required=('BUCKET_ARN',))
