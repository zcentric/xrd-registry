"""Render tests for Database: AWS RDS instance + Aurora, GCP Cloud SQL (render only). Guardrail engine itself: tests/core."""
import base64
import copy
from pathlib import Path

import yaml

from harness import fatal, run

DB = 'registry.xrds.database.Database'
EX = Path('xrds/database/examples')
NS = {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': 'default'}}
SETTINGS = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'xrd-registry-settings', 'namespace': 'crossplane-system'},
            'data': {'gcpProject': 'proj-1'}}
NET = {'apiVersion': 'platform.zcentric.com/v1alpha1', 'kind': 'NetworkLookup', 'metadata': {'name': 'main', 'namespace': 'default'},
       'status': {'conditions': [{'type': 'Ready', 'status': 'True'}],
                  'aws': {'vpcId': 'vpc-1', 'databaseSubnets': ['subnet-d1', 'subnet-d2'], 'privateSubnets': ['subnet-p1']},
                  'gcp': {'networkId': 'projects/proj-1/global/networks/main'}}}
CLUSTER = [NS, SETTINGS, NET]
KEY = 'arn:aws:kms:us-east-1:111122223333:key/abcd'
RETAIN = ['Observe', 'Create', 'Update', 'LateInitialize']
AT = {'id': 'x', 'arn': 'arn:aws:rds:us-east-1:1:db:x', 'address': 'db.example', 'endpoint': 'cluster.example',
      'readerEndpoint': 'reader.example', 'port': 5432, 'connectionName': 'proj-1:us-central1:x',
      'publicIpAddress': '203.0.113.5', 'privateIpAddress': '10.0.0.5', 'serviceAccountEmailAddress': 'sa@gcp-sa'}


def example(name):
    return yaml.safe_load((EX / f'{name}.yaml').read_text())


def xr(ex='minimal', block=None, **spec):
    x = example(ex)
    x['spec'].update(spec)
    p = x['spec']['provider']
    if block:
        sub = 'aurora' if p == 'aws' and x['spec'].get('aurora') else 'instance' if p == 'aws' else \
            'mysql' if x['spec']['engine'] == 'mysql' else 'postgresql'
        x['spec'][p][sub] = {**x['spec'][p].get(sub, {}), **block}
    return x


def live(out, at=None):
    """Observed state after everything from `out` exists (the Secret keeps its data)."""
    obs = {}
    for k, v in out['resources'].items():
        v = copy.deepcopy(v)
        if 'spec' in v:
            v['status'] = {'atProvider': {**AT, 'id': f'id-{k}', **(at or {})}}
        obs[k] = v
    return obs


def render(x, cluster=CLUSTER, rounds=4, observed=None):
    """Render like successive reconciles: each round observes what the previous one desired."""
    out = run(x, DB, cluster=cluster, observed=observed)
    for _ in range(rounds - 1):
        if fatal(out):
            break
        out = run(x, DB, observed=live(out), cluster=cluster)
    return out


def fp(out, key):
    return out['resources'][key]['spec']['forProvider']


def ok(out):
    assert not fatal(out), fatal(out)
    return out


def secret(out, key='credentials'):
    return {k: base64.b64decode(v).decode() for k, v in out['resources'][key]['data'].items()}


# --- AWS RDS instance ---------------------------------------------------------------------------------------------

def test_first_pass_composes_only_the_credentials_secret():
    out = ok(run(xr(), DB, cluster=CLUSTER))
    assert set(out['resources']) == {'credentials'}
    assert out['resources']['credentials']['metadata']['name'] == 'database-orders-credentials'
    assert len(secret(out)['password']) == 32


def test_aws_minimal_instance():
    out = ok(render(xr()))
    inst = fp(out, 'instance')
    assert inst['engine'] == 'postgres' and inst['engineVersion'] == '16.4' and inst['instanceClass'] == 'db.t4g.micro'
    assert inst['allocatedStorage'] == 20 and inst['username'] == 'app' and inst['storageEncrypted'] is True and inst['publiclyAccessible'] is False
    assert inst['passwordSecretRef'] == {'name': 'database-orders-credentials', 'key': 'password'}
    assert 'manageMasterUserPassword' not in inst  # registry default: password in the k8s Secret
    assert inst['identifier'] == 'example-orders'
    assert fp(out, 'parameter-group')['family'] == 'postgres16'
    assert 'option-group' not in out['resources']  # postgres has no option groups
    # the password stays the same across reconciles
    first = secret(out)['password']
    assert secret(run(xr(), DB, observed=live(out), cluster=CLUSTER))['password'] == first


def test_aws_connection_secret():
    out = ok(render(xr()))
    pw = secret(out)['password']
    sec = out['resources']['connection-secret']
    assert sec['metadata']['name'] == 'database-orders'
    data = secret(out, 'connection-secret')
    assert data == {'DATABASE_HOST': 'db.example', 'DATABASE_PORT': '5432', 'DATABASE_USER': 'app', 'DATABASE_NAME': 'app',
                    'DATABASE_PASSWORD': pw, 'DATABASE_ENGINE': 'postgres', 'DATABASE_REGION': 'us-east-1',
                    'DATABASE_URL': f'postgresql://app:{pw}@db.example:5432/app'}
    assert pw not in str(out['xr'])
    from registry.xrds.database.aws import _url
    assert _url('postgres', 'app', 'p@ss/w', 'h', 5432, 'db') == 'postgresql://app:p%40ss%2Fw@h:5432/db'


def test_aws_full_example():
    out = ok(render(xr('full')))
    inst = fp(out, 'instance')
    assert inst['engine'] == 'mysql' and inst['allocatedStorage'] == 50 and inst['multiAz'] is True
    assert inst['port'] == 3307 and inst['dbName'] == 'billing' and inst['backupRetentionPeriod'] == 14
    assert inst['maintenanceWindow'] == 'sun:05:00-sun:06:00'
    assert inst['dbSubnetGroupName'] == 'example-billing'
    assert fp(out, 'subnet-group')['subnetIds'] == ['subnet-d1', 'subnet-d2']
    assert fp(out, 'parameter-group')['family'] == 'mysql8.0'
    assert fp(out, 'option-group')['majorEngineVersion'] == '8.0' and inst['optionGroupName'] == 'example-billing'
    lg = out['resources']['log-group-slowquery']
    assert lg['metadata']['annotations']['crossplane.io/external-name'] == '/aws/rds/instance/example-billing/slowquery'
    assert lg['spec']['forProvider']['retentionInDays'] == 30
    assert inst['tags']['tier'] == 'primary' and inst['tags']['team'] == 'payments'


def test_networkref_uses_the_lookups_db_subnet_group():
    net = copy.deepcopy(NET)
    net['status']['aws']['databaseSubnetGroupName'] = 'main-db'
    out = ok(render(xr(networkRef={'name': 'main'}), cluster=[NS, SETTINGS, net]))
    assert fp(out, 'instance')['dbSubnetGroupName'] == 'main-db' and 'subnet-group' not in out['resources']
    # an explicit tier makes a group from that tier
    out = ok(render(xr(networkRef={'name': 'main', 'subnets': 'private'}), cluster=[NS, SETTINGS, net]))
    assert fp(out, 'subnet-group')['subnetIds'] == ['subnet-p1']


def test_managed_master_password_uses_secrets_manager():
    at = {'masterUserSecret': [{'secretArn': 'arn:aws:secretsmanager:us-east-1:1:secret:rds'}]}
    x = xr(block={'manageMasterUserPassword': True, 'manageMasterUserPasswordRotation': True,
                  'masterUserPasswordRotationAutomaticallyAfterDays': 30})
    out = run(x, DB, cluster=CLUSTER)
    out = ok(run(x, DB, observed=live(out, at), cluster=CLUSTER))
    assert 'credentials' not in out['resources']
    inst = fp(out, 'instance')
    assert inst['manageMasterUserPassword'] is True and 'passwordSecretRef' not in inst
    rot = fp(out, 'secret-rotation')
    assert rot['secretId'].endswith(':rds') and rot['rotationRules'] == {'automaticallyAfterDays': 30}


def test_root_field_rejections():
    assert 'Aurora' in fatal(render(xr(engine='mariadb', aurora=True)))[0]
    assert 'storageGb' in fatal(render(xr('aurora', storageGb=10)))[0]
    assert 'username' in fatal(render(xr(username=None)))[0]
    assert 'storageGb' in fatal(render(xr(storageGb=None)))[0]


def test_consumer_cloud_field_wins_over_root():
    out = ok(render(xr(storageGb=20, block={'allocatedStorage': 30})))
    assert fp(out, 'instance')['allocatedStorage'] == 30


def test_aws_encryption_key_root_field():
    inst = fp(ok(render(xr(encryptionKey={'aws': KEY}))), 'instance')
    assert inst['kmsKeyId'] == KEY and inst['storageEncrypted'] is True


def test_aws_deletion_policies():
    retain = ok(render(xr()))
    assert fp(retain, 'instance')['deletionProtection'] is True
    assert retain['resources']['instance']['spec']['managementPolicies'] == RETAIN
    assert 'managementPolicies' not in retain['resources']['credentials'].get('spec', {})
    delete = ok(render(xr(deletionPolicy='Delete')))
    inst = fp(delete, 'instance')
    assert inst['deletionProtection'] is False and inst['skipFinalSnapshot'] is False
    assert inst['finalSnapshotIdentifier'].startswith('final-example-orders-') and len(inst['finalSnapshotIdentifier']) == 29
    assert delete['resources']['instance']['spec']['managementPolicies'] == ['*']
    force = fp(ok(render(xr(deletionPolicy='Force'))), 'instance')
    assert force['skipFinalSnapshot'] is True and 'finalSnapshotIdentifier' not in force
    # a contradicting consumer value is rejected, not overridden
    assert 'deletionProtection' in fatal(render(xr(deletionPolicy='Delete', block={'deletionProtection': True})))[0]
    assert 'skipFinalSnapshot' in fatal(render(xr(deletionPolicy='Force', block={'skipFinalSnapshot': False})))[0]


def test_baseline_guardrail():
    g = example('guardrail-baseline')
    out = ok(render(xr(), cluster=CLUSTER + [g]))
    inst = fp(out, 'instance')
    assert inst['publiclyAccessible'] is False and inst['backupRetentionPeriod'] == 7
    assert out['resources']['instance']['spec']['managementPolicies'] == RETAIN
    assert 'publiclyAccessible' in fatal(render(xr(block={'publiclyAccessible': True}), cluster=CLUSTER + [g]))[0]
    assert fatal(render(xr(deletionPolicy='Force'), cluster=CLUSTER + [g]))
    # a root value set by the consumer wins over a Guardrail default
    assert fp(ok(render(xr(backupRetentionDays=3), cluster=CLUSTER + [g])), 'instance')['backupRetentionPeriod'] == 3


def test_org_tags_win_and_reserved_rejected():
    inst = fp(ok(render(xr(tags={'team': 'a'}))), 'instance')
    assert inst['tags'] == {'team': 'a', 'managed-by': 'crossplane', 'xr-namespace': 'default', 'xr-name': 'orders'}
    assert fatal(render(xr(tags={'managed-by': 'me'})))


def test_live_database_kept_when_credentials_secret_is_missing():
    out = ok(render(xr()))
    observed = live(out)
    del observed['credentials']
    again = ok(run(xr(), DB, observed=observed, cluster=CLUSTER))
    assert 'instance' in again['resources'] and 'credentials' in again['resources']


def test_dependency_missing_on_create_and_lost_on_live_xr():
    x = xr('full')
    first = run(x, DB, cluster=[NS, SETTINGS])
    assert not fatal(first) and first['resources'] == {}
    assert 'Waiting for NetworkLookup main' in first['xr']['status']['message']
    out = ok(render(x))
    lost = run(x, DB, observed=live(out), cluster=[NS, SETTINGS])
    assert set(lost['resources']) == set(out['resources'])


# --- AWS Aurora ---------------------------------------------------------------------------------------------------

def test_aurora_minimal_cluster():
    out = ok(render(xr('aurora')))
    cl = fp(out, 'cluster')
    assert cl['engine'] == 'aurora-postgresql' and cl['engineMode'] == 'provisioned' and cl['port'] == 5432
    assert cl['masterUsername'] == 'app' and cl['storageEncrypted'] is True
    assert cl['masterPasswordSecretRef'] == {'name': 'database-catalog-credentials', 'key': 'password'}
    assert cl['vpcSecurityGroupIds'] == ['id-security-group'] and cl['dbSubnetGroupName'] == 'example-catalog'
    assert fp(out, 'security-group')['vpcId'] == 'vpc-1'
    for key in ('one', 'two'):
        ci = out['resources'][f'instance-{key}']
        assert ci['metadata']['annotations']['crossplane.io/external-name'] == f'example-catalog-{key}'
        assert ci['spec']['forProvider']['instanceClass'] == 'db.r6g.large'
    assert out['xr']['status']['readerEndpoint']['address'] == 'reader.example'


def test_aurora_needs_a_vpc_for_its_security_group():
    x = xr('aurora')
    del x['spec']['networkRef']
    assert 'vpcId' in fatal(render(x))[0]
    x['spec']['aws']['aurora']['createSecurityGroup'] = False
    assert 'security-group' not in ok(render(x))['resources']


def test_aurora_full_example():
    out = ok(render(xr('aurora-full')))
    cl = fp(out, 'cluster')
    assert cl['engine'] == 'aurora-mysql' and cl['port'] == 3306 and cl['skipFinalSnapshot'] is True
    assert cl['preferredMaintenanceWindow'] == 'sat:03:00-sat:04:00' and cl['dbClusterParameterGroupName'] == 'example-search'
    assert fp(out, 'instance-reader')['instanceClass'] == 'db.r6g.xlarge'
    assert fp(out, 'endpoint-analytics')['customEndpointType'] == 'READER'
    rule = fp(out, 'sg-ingress-vpc')
    assert rule['fromPort'] == 3306 and rule['toPort'] == 3306 and rule['securityGroupId'] == 'id-security-group'
    pol = fp(out, 'autoscaling-policy')
    assert pol['resourceId'] == 'cluster:example-search'
    assert pol['targetTrackingScalingPolicyConfiguration']['targetValue'] == 70
    assert fp(out, 'autoscaling-target')['maxCapacity'] == 4
    assert out['resources']['log-group-audit']['metadata']['annotations']['crossplane.io/external-name'] \
        == '/aws/rds/cluster/example-search/audit'


# --- GCP Cloud SQL ------------------------------------------------------------------------------------------------

def test_gcp_minimal_postgres():
    out = ok(render(xr('gcp-minimal')))
    inst = fp(out, 'instance')
    assert inst['databaseVersion'] == 'POSTGRES_16' and inst['project'] == 'proj-1' and inst['region'] == 'us-central1'
    st = inst['settings']
    assert st['tier'] == 'db-f1-micro' and st['availabilityType'] == 'ZONAL' and st['connectorEnforcement'] == 'NOT_REQUIRED'
    assert st['userLabels']['managed-by'] == 'crossplane'
    assert inst['deletionProtection'] is True and st['deletionProtectionEnabled'] is True
    user = fp(out, 'user')
    assert user['passwordSecretRef'] == {'name': 'database-orders-credentials', 'key': 'password'}
    assert user['instance'] == 'id-instance' and out['resources']['user']['metadata']['annotations'][
        'crossplane.io/external-name'] == 'default'
    assert fp(out, 'database')['instance'] == 'id-instance'
    assert out['xr']['status']['endpoint'] == {'address': '203.0.113.5', 'port': 5432}


def test_gcp_full_postgres():
    out = ok(render(xr('gcp-full')))
    inst = fp(out, 'instance')
    st = inst['settings']
    assert st['availabilityType'] == 'REGIONAL' and st['diskSize'] == 50
    assert st['ipConfiguration']['privateNetwork'] == 'projects/proj-1/global/networks/main'
    assert st['backupConfiguration']['backupRetentionSettings'] == {'retainedBackups': 14, 'retentionUnit': 'COUNT'}
    assert st['backupConfiguration']['pointInTimeRecoveryEnabled'] is True  # REGIONAL needs PITR (module)
    assert st['maintenanceWindow'] == {'day': 7, 'hour': 5, 'updateTrack': 'canary'}
    assert st['insightsConfig']['queryInsightsEnabled'] is True and st['insightsConfig']['queryStringLength'] == 2048
    assert st['finalBackupConfig'] == {'enabled': True, 'retentionDays': 7}  # deletionPolicy Delete
    assert inst['deletionProtection'] is False
    assert set(secret(out)) == {'password', 'user-reporting'}
    assert fp(out, 'user-reporting')['passwordSecretRef']['key'] == 'user-reporting'
    iam = out['resources']['iam-user-app']
    assert iam['spec']['forProvider']['type'] == 'CLOUD_IAM_SERVICE_ACCOUNT'
    assert iam['metadata']['annotations']['crossplane.io/external-name'] == 'billing-app@my-project.iam'
    rep = out['resources']['replica-0']
    assert rep['metadata']['annotations']['crossplane.io/external-name'] == 'example-billing-replica0'
    assert rep['spec']['forProvider']['masterInstanceName'] == 'id-instance'
    assert rep['spec']['forProvider']['region'] == 'us-central1'
    assert out['xr']['status']['endpoint']['address'] == '10.0.0.5'  # private network → private IP


def test_gcp_mysql_users():
    out = ok(render(xr('gcp-mysql')))
    assert fp(out, 'instance')['databaseVersion'] == 'MYSQL_8_0'
    assert fp(out, 'instance')['settings']['availabilityType'] == 'ZONAL'
    assert fp(out, 'user')['host'] == '%' and fp(out, 'user-readonly')['host'] == '10.%'


def test_gcp_rejections():
    assert 'mariadb' in fatal(render(xr('gcp-minimal', engine='mariadb')))[0]
    assert 'port' in fatal(render(xr('gcp-minimal', port=5433)))[0]
    assert 'randomPassword' in fatal(render(xr('gcp-minimal', block={'additionalUsers': [
        {'name': 'u', 'randomPassword': False}]})))[0]
    assert 'deletionProtection' in fatal(render(xr('gcp-minimal', deletionPolicy='Delete',
                                                   block={'deletionProtection': True})))[0]
    assert 'project' not in fp(ok(render(xr('gcp-minimal'), cluster=[NS, NET])), 'instance')  # ProviderConfig's project


def test_gcp_force_and_baseline():
    st = fp(ok(render(xr('gcp-minimal', deletionPolicy='Force'))), 'instance')['settings']
    assert 'finalBackupConfig' not in st and st['deletionProtectionEnabled'] is False
    g = example('guardrail-baseline')
    st = fp(ok(render(xr('gcp-minimal'), cluster=CLUSTER + [g])), 'instance')['settings']
    assert st['ipConfiguration']['sslMode'] == 'ENCRYPTED_ONLY'
    assert st['backupConfiguration']['backupRetentionSettings']['retainedBackups'] == 7
