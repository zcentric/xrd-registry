"""Database (aws: RDS instance + Aurora) on OrbStack k8s + aws-emulator. Run: make up install && make e2e XRD=database"""
import json
import subprocess
import uuid
from pathlib import Path

import pytest
import yaml

from conftest import K, apply, condition, get, kubectl, secret_data, wait_for

pytestmark = pytest.mark.e2e
EX = Path('xrds/database/examples')
XR = 'database.platform.zcentric.com'
LOOKUP = 'networklookup.platform.zcentric.com'
RUN = uuid.uuid4().hex[:5]  # emulator state outlives runs and Retain orphans databases: AWS names are per run


def database(ns, name, ex='minimal', **spec):
    x = yaml.safe_load((EX / f'{ex}.yaml').read_text())
    x['metadata'] = {'name': 'd', 'namespace': ns}
    x['spec'].update({'name': name, **spec})
    return x


def ready(ns, kind=XR, name='d', timeout=420):
    return wait_for(lambda: condition(get(kind, name, ns), 'Ready').get('status') == 'True' and get(kind, name, ns),
                    timeout=timeout, what=f'{ns}/{name} Ready')


@pytest.fixture(scope='module')
def rds(aws):
    return aws('rds')


def instance(rds, ident):
    try:
        return rds.describe_db_instances(DBInstanceIdentifier=ident)['DBInstances'][0]
    except rds.exceptions.DBInstanceNotFoundFault:
        return None


def tags(rds, arn):
    return {t['Key']: t['Value'] for t in rds.list_tags_for_resource(ResourceName=arn)['TagList']}


@pytest.fixture(scope='module')
def vpc(aws):
    """A VPC with database subnets in two AZs, named like terraform-aws-modules/vpc does."""
    ec2 = aws('ec2')
    tag = f'e2e-db-{RUN}'
    v = ec2.create_vpc(CidrBlock='10.30.0.0/16', TagSpecifications=[
        {'ResourceType': 'vpc', 'Tags': [{'Key': 'Name', 'Value': tag}]}])['Vpc']['VpcId']
    for i, az in enumerate('ab'):
        ec2.create_subnet(VpcId=v, CidrBlock=f'10.30.{i}.0/24', AvailabilityZone=f'us-east-1{az}', TagSpecifications=[
            {'ResourceType': 'subnet', 'Tags': [{'Key': 'Name', 'Value': f'{tag}-db-us-east-1{az}'}]}])
    yield {'id': v, 'tag': tag}
    ec2.delete_tags(Resources=[v], Tags=[{'Key': 'Name'}])  # untag: Retained databases may still hold the subnets


@pytest.fixture
def guarded(namespace):
    """Baseline Guardrail scoped to this test's namespace only."""
    kubectl('label', 'namespace', namespace, f'xrd-e2e={namespace}')
    g = yaml.safe_load((EX / 'guardrail-baseline.yaml').read_text())
    g['metadata']['name'] = namespace
    g['spec']['namespaceSelector'] = {'matchLabels': {'xrd-e2e': namespace}}
    apply(g)
    wait_for(lambda: (get('guardrail.platform.zcentric.com', namespace) or {}).get('status', {}).get('valid') is True,
             what='Guardrail valid')
    yield namespace
    kubectl('delete', 'guardrail.platform.zcentric.com', namespace, check=False)


def test_instance_ready_with_connection_secret(namespace, rds):
    name = f'e2e-{RUN}-inst'
    apply(database(namespace, name, deletionPolicy='Delete'))
    xr = ready(namespace)
    db = instance(rds, name)
    assert db['Engine'] == 'postgres' and db['DBInstanceClass'] == 'db.t4g.micro' and db['MasterUsername'] == 'app'
    assert db['StorageEncrypted'] is True and db.get('DeletionProtection') is not True
    assert tags(rds, db['DBInstanceArn'])['managed-by'] == 'crossplane'
    assert rds.describe_db_parameter_groups(DBParameterGroupName=name)['DBParameterGroups'][0]['DBParameterGroupFamily'] \
        == 'postgres16'
    creds = secret_data('database-d-credentials', namespace)
    conn = secret_data('database-d', namespace)
    assert conn['DATABASE_PASSWORD'] == creds['password'] and len(creds['password']) == 32
    assert conn['DATABASE_HOST'] == xr['status']['endpoint']['address'] and conn['DATABASE_USER'] == 'app'
    assert conn['DATABASE_URL'].startswith('postgresql://app:') and conn['DATABASE_URL'].endswith('/app')
    assert creds['password'] not in json.dumps(xr)
    kubectl('delete', XR, 'd', '-n', namespace, '--wait', '--timeout=5m')
    wait_for(lambda: instance(rds, name) is None or instance(rds, name)['DBInstanceStatus'] == 'deleting',
             what='instance deleted')


def test_aurora_cluster_with_two_instances(namespace, vpc, rds):
    apply({'apiVersion': 'platform.zcentric.com/v1alpha1', 'kind': 'NetworkLookup',
           'metadata': {'name': 'main', 'namespace': namespace},
           'spec': {'provider': 'aws', 'aws': {'region': 'us-east-1', 'vpcTags': {'Name': vpc['tag']},
                                               'subnetSuffixes': {'database': 'db'}}}})
    ready(namespace, LOOKUP, 'main')
    name = f'e2e-{RUN}-aur'
    apply(database(namespace, name, ex='aurora', deletionPolicy='Force'))
    xr = ready(namespace)
    cl = rds.describe_db_clusters(DBClusterIdentifier=name)['DBClusters'][0]
    assert cl['Engine'] == 'aurora-postgresql' and cl['MasterUsername'] == 'app' and cl['StorageEncrypted'] is True
    assert tags(rds, cl['DBClusterArn'])['managed-by'] == 'crossplane'
    members = rds.describe_db_instances(Filters=[{'Name': 'db-cluster-id', 'Values': [name]}])['DBInstances']
    assert sorted(m['DBInstanceIdentifier'] for m in members) == [f'{name}-one', f'{name}-two']
    assert xr['status']['endpoint']['address'] and xr['status']['aws']['securityGroupId'].startswith('sg-')
    conn = secret_data('database-d', namespace)
    assert conn['DATABASE_HOST'] == xr['status']['endpoint']['address'] and conn['DATABASE_PASSWORD']


def test_baseline_guardrail_reaches_aws(guarded, rds):
    name = f'e2e-{RUN}-g'
    apply(database(guarded, name, deletionPolicy='Delete'))
    xr = ready(guarded)
    assert xr['status']['guardrails']['applied'] == [guarded]
    db = instance(rds, name)
    assert db['PubliclyAccessible'] is False and db['BackupRetentionPeriod'] == 7 and db['AutoMinorVersionUpgrade'] is True


def test_violation_rejected(guarded, rds):
    name = f'e2e-{RUN}-bad'
    x = database(guarded, name)
    x['spec']['aws']['instance']['publiclyAccessible'] = True
    apply(x)
    xr = wait_for(lambda: condition(get(XR, 'd', guarded), 'Synced').get('status') == 'False' and get(XR, 'd', guarded),
                  what='Synced=False')
    assert 'publiclyAccessible' in condition(xr, 'Synced')['message'] and guarded in condition(xr, 'Synced')['message']
    assert instance(rds, name) is None


def test_retain_protects_and_keeps_instance(namespace, rds):
    name = f'e2e-{RUN}-keep'
    apply(database(namespace, name))
    ready(namespace)
    assert instance(rds, name)['DeletionProtection'] is True
    kubectl('delete', XR, 'd', '-n', namespace, '--wait', '--timeout=3m')
    assert instance(rds, name) is not None
    rds.modify_db_instance(DBInstanceIdentifier=name, DeletionProtection=False, ApplyImmediately=True)
    rds.delete_db_instance(DBInstanceIdentifier=name, SkipFinalSnapshot=True)  # the emulator keeps state until restart


def test_schema_rejects_bad_specs(namespace):
    def rejected(obj):
        r = subprocess.run(K + ['apply', '--dry-run=server', '-f', '-'], input=json.dumps(obj), text=True, capture_output=True)
        return r.returncode != 0 and r.stderr
    assert 'should match' in rejected(database(namespace, 'Bad_Name'))
    no_block = database(namespace, 'ok-name')
    del no_block['spec']['aws']
    assert 'spec.aws is required' in rejected(no_block)
    assert 'engine mariadb is AWS RDS only' in rejected(database(namespace, 'ok-name', ex='gcp-minimal', engine='mariadb'))
    assert 'aws.aurora is for aurora: true' in rejected(database(namespace, 'ok-name', ex='aurora', aurora=False))
    assert 'aurora is AWS only' in rejected(database(namespace, 'ok-name', engine='mariadb', aurora=True))


# --- engine upgrades in the maintenance window (upgrade.py) -------------------------------------------------------

def window(offset):
    """spec.maintenanceWindow starting `offset` from now (UTC): -10 min puts now inside the one-hour window."""
    import datetime
    t = datetime.datetime.now(datetime.UTC) + offset
    return {'day': t.strftime('%A').lower(), 'startTime': t.strftime('%H:%M')}


def upgrade_status(ns):
    return ((get(XR, 'd', ns) or {}).get('status', {}).get('aws') or {}).get('upgrade') or {}


def test_instance_upgrade_waits_for_the_window(namespace, rds):
    import datetime
    name = f'e2e-{RUN}-up'
    apply(database(namespace, name, deletionPolicy='Delete', maintenanceWindow=window(datetime.timedelta(days=3))))
    ready(namespace)
    x = database(namespace, name, deletionPolicy='Delete', maintenanceWindow=window(datetime.timedelta(days=3)),
                 engineVersion='17.2')
    x['spec']['aws']['instance']['allowMajorVersionUpgrade'] = True
    apply(x)
    wait_for(lambda: upgrade_status(namespace).get('state') == 'Waiting', what='upgrade Waiting')
    assert instance(rds, name)['EngineVersion'].startswith('16.')

    x['spec']['maintenanceWindow'] = window(-datetime.timedelta(minutes=10))
    apply(x)
    wait_for(lambda: upgrade_status(namespace).get('state') == 'Done', timeout=420, what='upgrade Done')
    db = instance(rds, name)
    assert db['EngineVersion'] == '17.2'
    assert [g['DBParameterGroupName'] for g in db['DBParameterGroups']] == [f'{name}-postgres17']
    kubectl('delete', XR, 'd', '-n', namespace, '--wait', '--timeout=5m')


def test_aurora_blue_green_upgrade_deletes_the_old_cluster(namespace, vpc, rds):
    import datetime
    apply({'apiVersion': 'platform.zcentric.com/v1alpha1', 'kind': 'NetworkLookup',
           'metadata': {'name': 'main', 'namespace': namespace},
           'spec': {'provider': 'aws', 'aws': {'region': 'us-east-1', 'vpcTags': {'Name': vpc['tag']},
                                               'subnetSuffixes': {'database': 'db'}}}})
    ready(namespace, LOOKUP, 'main')
    name = f'e2e-{RUN}-bg'
    x = database(namespace, name, ex='aurora', deletionPolicy='Force', highAvailability=False,
                 maintenanceWindow=window(-datetime.timedelta(minutes=10)))
    x['spec']['aws']['aurora'].update({
        'instances': {'one': {}}, 'upgrade': {'oldCluster': 'Delete'},
        'clusterParameterGroup': {'family': 'aurora-postgresql16', 'parameters': [
            {'name': 'rds.logical_replication', 'value': '1', 'applyMethod': 'pending-reboot'}]}})
    apply(x)
    ready(namespace)
    x['spec']['engineVersion'] = '17.4'
    x['spec']['aws']['aurora']['clusterParameterGroup']['family'] = 'aurora-postgresql17'
    apply(x)
    wait_for(lambda: (upgrade_status(namespace).get('oldCluster') or {}).get('state') == 'Deleted', timeout=900,
             what='switched over and old cluster deleted')
    st = upgrade_status(namespace)
    assert st['state'] == 'Done' and st['strategy'] == 'BlueGreen' and st['to'] == '17.4'
    cl = rds.describe_db_clusters(DBClusterIdentifier=name)['DBClusters'][0]
    assert cl['EngineVersion'].startswith('17.4') and cl['DBClusterParameterGroup'] == f'{name}-aurora-postgresql17'
    assert rds.describe_blue_green_deployments()['BlueGreenDeployments'] == [] or all(
        b['Status'] == 'DELETING' or b['Source'].rsplit(':', 1)[-1] not in (name, st['oldCluster']['name'])
        for b in rds.describe_blue_green_deployments()['BlueGreenDeployments'])
    ready(namespace)
