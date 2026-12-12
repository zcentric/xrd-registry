"""Bucket policy assembly, mirroring terraform-aws-modules/s3-bucket/aws 5.18.0 (main.tf policy documents)."""
import json

# ELB service accounts for regions created before August 2022 (module locals.elb_service_accounts).
ELB_SERVICE_ACCOUNTS = {
    'us-east-1': '127311923021', 'us-east-2': '033677994240', 'us-west-1': '027434742980',
    'us-west-2': '797873946194', 'af-south-1': '098369216593', 'ap-east-1': '754344448648',
    'ap-south-1': '718504428378', 'ap-northeast-1': '582318560864', 'ap-northeast-2': '600734575887',
    'ap-northeast-3': '383597477331', 'ap-southeast-1': '114774131450', 'ap-southeast-2': '783225319266',
    'ap-southeast-3': '589379963580', 'ca-central-1': '985666609251', 'eu-central-1': '054676820928',
    'eu-west-1': '156460612806', 'eu-west-2': '652711504416', 'eu-west-3': '009996457667',
    'eu-south-1': '635631232127', 'eu-north-1': '897822967062', 'me-south-1': '076674570225',
    'sa-east-1': '507241528517', 'us-gov-west-1': '048591011584', 'us-gov-east-1': '190560391635',
    'cn-north-1': '638102146993', 'cn-northwest-1': '037604701340',
}

ATTACH_FLAGS = (
    'attachRequireLatestTlsPolicy', 'attachAccessLogDeliveryPolicy', 'attachElbLogDeliveryPolicy',
    'attachLbLogDeliveryPolicy', 'attachCloudtrailLogDeliveryPolicy', 'attachDenyInsecureTransportPolicy',
    'attachInventoryDestinationPolicy', 'attachAnalyticsDestinationPolicy', 'attachDenyIncorrectEncryptionHeaders',
    'attachDenyIncorrectKmsKeySse', 'attachDenyUnencryptedObjectUploads', 'attachDenySsecEncryptedObjectUploads',
    'attachPolicy', 'attachWafLogDeliveryPolicy',
)
NEEDS_ACCOUNT = ('attachWafLogDeliveryPolicy',)


def _stmt(sid, effect, actions, resources, principal, conditions=()):
    s = {'Sid': sid, 'Effect': effect, 'Principal': principal, 'Action': actions, 'Resource': resources}
    cond = {}
    for test, var, values in conditions:
        cond.setdefault(test, {})[var] = values[0] if len(values) == 1 else values
    if cond:
        s['Condition'] = cond
    if not sid:
        del s['Sid']
    return s


def _org(values, var='aws:ResourceOrgID'):
    return [('StringEquals', var, values)] if values else []


def wanted(s: dict) -> bool:
    return any(s.get(f) is True for f in ATTACH_FLAGS)


def build(s: dict, arn: str, bucket_id: str, account: str | None, partition: str, region: str,
          directory: bool) -> str:
    """Combined policy JSON. Statement order follows the module's source_policy_documents."""
    any_ = {'AWS': '*'}
    svc = lambda name: {'Service': name}  # noqa: E731
    obj = f'{arn}/*'
    st = []
    if not directory:
        if s.get('attachElbLogDeliveryPolicy'):
            if region in ELB_SERVICE_ACCOUNTS:
                st.append(_stmt(f'ELBRegion{region.title()}', 'Allow', 's3:PutObject', obj,
                                {'AWS': f'arn:{partition}:iam::{ELB_SERVICE_ACCOUNTS[region]}:root'}))
            st.append(_stmt('', 'Allow', 's3:PutObject', obj, svc('logdelivery.elasticloadbalancing.amazonaws.com')))
        if s.get('attachLbLogDeliveryPolicy'):
            orgs = s.get('lbLogDeliveryPolicySourceOrganizations') or []
            st.append(_stmt('AlbNlbLogDeliveryWrite', 'Allow', 's3:PutObject', obj, svc('delivery.logs.amazonaws.com'),
                            [('StringEquals', 's3:x-amz-acl', ['bucket-owner-full-control'])] + _org(orgs)))
            st.append(_stmt('AlbNlbLogDeliveryAclCheck', 'Allow', ['s3:GetBucketAcl', 's3:ListBucket'], arn,
                            svc('delivery.logs.amazonaws.com'), _org(orgs)))
        if s.get('attachAccessLogDeliveryPolicy'):
            orgs = s.get('accessLogDeliveryPolicySourceOrganizations') or []
            cond = []
            if s.get('accessLogDeliveryPolicySourceBuckets'):
                cond.append(('ForAnyValue:ArnLike', 'aws:SourceArn', s['accessLogDeliveryPolicySourceBuckets']))
            if s.get('accessLogDeliveryPolicySourceAccounts'):
                cond.append(('ForAnyValue:StringEquals', 'aws:SourceAccount', s['accessLogDeliveryPolicySourceAccounts']))
            st.append(_stmt('AWSAccessLogDeliveryWrite', 'Allow', 's3:PutObject', obj, svc('logging.s3.amazonaws.com'),
                            cond + _org(orgs)))
            st.append(_stmt('AWSAccessLogDeliveryAclCheck', 'Allow', 's3:GetBucketAcl', arn,
                            svc('logging.s3.amazonaws.com'), _org(orgs)))
        if s.get('attachCloudtrailLogDeliveryPolicy'):
            st.append(_stmt('AWSCloudTrailAclCheck', 'Allow', 's3:GetBucketAcl', arn, svc('cloudtrail.amazonaws.com')))
            st.append(_stmt('AWSCloudTrailWrite', 'Allow', 's3:PutObject', f'{arn}/AWSLogs/*',
                            svc('cloudtrail.amazonaws.com'),
                            [('StringEquals', 's3:x-amz-acl', ['bucket-owner-full-control'])]))
        if s.get('attachRequireLatestTlsPolicy'):
            st.append(_stmt('denyOutdatedTLS', 'Deny', 's3:*', [arn, obj], any_,
                            [('NumericLessThan', 's3:TlsVersion', ['1.2'])]))
        if s.get('attachDenyInsecureTransportPolicy'):
            st.append(_stmt('denyInsecureTransport', 'Deny', 's3:*', [arn, obj], any_,
                            [('Bool', 'aws:SecureTransport', ['false'])]))
        if s.get('attachDenyUnencryptedObjectUploads'):
            st.append(_stmt('denyUnencryptedObjectUploads', 'Deny', 's3:PutObject', obj, any_,
                            [('Null', 's3:x-amz-server-side-encryption', ['true'])]))
        if s.get('attachDenySsecEncryptedObjectUploads'):
            st.append(_stmt('denySSECEncryptedObjectUploads', 'Deny', 's3:PutObject', obj, any_,
                            [('Null', 's3:x-amz-server-side-encryption-customer-algorithm', ['false'])]))
        if s.get('attachDenyIncorrectKmsKeySse'):
            st.append(_stmt('denyIncorrectKmsKeySse', 'Deny', 's3:PutObject', obj, any_,
                            [('StringNotEquals', 's3:x-amz-server-side-encryption-aws-kms-key-id',
                              [s['allowedKmsKeyArn']])]))
        if s.get('attachDenyIncorrectEncryptionHeaders'):
            sse = (((s.get('serverSideEncryptionConfiguration') or {}).get('rule') or {})
                   .get('applyServerSideEncryptionByDefault') or {}).get('sseAlgorithm')
            st.append(_stmt('denyIncorrectEncryptionHeaders', 'Deny', 's3:PutObject', obj, any_,
                            [('StringNotEquals', 's3:x-amz-server-side-encryption',
                              ['aws:kms' if sse == 'aws:kms' else 'AES256'])]))
        if s.get('attachInventoryDestinationPolicy') or s.get('attachAnalyticsDestinationPolicy'):
            def pick(self_flag, value, self_value):
                return self_value if s.get(self_flag) else value
            arns = [a for a in dict.fromkeys([
                pick('inventorySelfSourceDestination', s.get('inventorySourceBucketArn'), arn),
                pick('analyticsSelfSourceDestination', s.get('analyticsSourceBucketArn'), arn)]) if a]
            accounts = [a for a in dict.fromkeys([
                pick('inventorySelfSourceDestination', s.get('inventorySourceAccountId'), account),
                pick('analyticsSelfSourceDestination', s.get('analyticsSourceAccountId'), account)]) if a]
            st.append(_stmt('destinationInventoryAndAnalyticsPolicy', 'Allow', 's3:PutObject', obj,
                            svc('s3.amazonaws.com'),
                            [('ArnLike', 'aws:SourceArn', arns), ('StringEquals', 'aws:SourceAccount', accounts),
                             ('StringEquals', 's3:x-amz-acl', ['bucket-owner-full-control'])]))
    if s.get('attachPolicy') and s.get('policy'):
        user = s['policy'].replace('_S3_BUCKET_ID_', bucket_id).replace('_S3_BUCKET_ARN_', arn)
        if '_AWS_ACCOUNT_ID_' in user:
            if not account:
                raise ValueError('aws.policy uses _AWS_ACCOUNT_ID_ but the registry has no AWS account id configured')
            user = user.replace('_AWS_ACCOUNT_ID_', account)
        try:
            doc = json.loads(user)
        except json.JSONDecodeError as e:
            raise ValueError(f'aws.policy is not valid JSON: {e}') from None
        stmts = doc.get('Statement', [])
        st.extend(stmts if isinstance(stmts, list) else [stmts])
    if not directory and s.get('attachWafLogDeliveryPolicy'):
        if not account:
            raise ValueError('aws.attachWafLogDeliveryPolicy needs the registry AWS account id (chart value aws.accountId)')
        logs = f'arn:{partition}:logs:*:{account}:*'
        st.append(_stmt('WafLogDeliveryWrite', 'Allow', 's3:PutObject', f'{arn}/AWSLogs/{account}/*',
                        svc('delivery.logs.amazonaws.com'),
                        [('StringEquals', 's3:x-amz-acl', ['bucket-owner-full-control']),
                         ('StringEquals', 'aws:SourceAccount', [account]), ('ArnLike', 'aws:SourceArn', [logs])]))
        st.append(_stmt('WafLogDeliveryAclCheck', 'Allow', 's3:GetBucketAcl', arn, svc('delivery.logs.amazonaws.com'),
                        [('StringEquals', 'aws:SourceAccount', [account]), ('ArnLike', 'aws:SourceArn', [logs])]))
    sids = [x['Sid'] for x in st if x.get('Sid')]
    dupes = sorted({x for x in sids if sids.count(x) > 1})
    if dupes:
        raise ValueError(f'bucket policy has duplicate statement Sids: {", ".join(dupes)}')
    return json.dumps({'Version': '2012-10-17', 'Statement': st}, separators=(',', ':'))
