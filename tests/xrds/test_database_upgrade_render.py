"""Engine upgrades in the maintenance window (python/registry/xrds/database/upgrade.py): held version, in-place in the window,
Aurora blue/green through a stubbed RDS client, and the old cluster after the switchover."""
import copy
import datetime

import boto3
import pytest
from botocore.stub import ANY, Stubber

import test_database_render as d
from harness import fatal, run
from registry.xrds.database import upgrade

WINDOW = 'sun:23:30-mon:00:30'
INSIDE = datetime.datetime(2026, 12, 14, 0, 10, tzinfo=datetime.UTC)    # Monday 00:10: the window wrapped
OUTSIDE = datetime.datetime(2026, 12, 14, 0, 31, tzinfo=datetime.UTC)
ARN = 'arn:aws:rds:us-east-1:1:cluster:example-catalog'
BG = 'bgd-abc'


@pytest.mark.parametrize('now,expected', [(INSIDE, True), (OUTSIDE, False),
                                          (datetime.datetime(2026, 12, 13, 23, 29, tzinfo=datetime.UTC), False),
                                          (datetime.datetime(2026, 12, 13, 23, 30, tzinfo=datetime.UTC), True)])
def test_in_window(now, expected):
    assert upgrade.in_window(WINDOW, now) is expected


@pytest.mark.parametrize('target,actual,expected', [
    ('17', '16.4', True), ('16', '16.8', False), ('16.4', '16.4', False), ('16.4', '16.6', False), ('16.6', '16.4', True),
    ('8.0.mysql_aurora.3.08.0', '8.0.mysql_aurora.3.05.2', True)])
def test_newer(target, actual, expected):
    assert upgrade.newer(target, actual) is expected


@pytest.fixture
def clock(monkeypatch):
    def at(now):
        monkeypatch.setattr(upgrade, '_now', lambda: now)
    at(OUTSIDE)
    return at


@pytest.fixture
def rds(monkeypatch):
    client = boto3.client('rds', region_name='us-east-1', aws_access_key_id='x', aws_secret_access_key='x')
    monkeypatch.setattr(upgrade, '_client', lambda region: client)
    with Stubber(client) as stub:
        yield stub
        stub.assert_no_pending_responses()


def running(x, version, **at):
    """Observed state of x fully created, AWS running `version`."""
    out = d.render(x)
    assert not fatal(out), fatal(out)
    return d.live(out, {'engineVersionActual': version, 'maintenanceWindow': WINDOW, 'preferredMaintenanceWindow': WINDOW,
                        'arn': ARN, **at})


def bump(x, version, status=None, **block):
    y = copy.deepcopy(x)
    y['spec']['engineVersion'] = version
    sub = 'aurora' if y['spec'].get('aurora') else 'instance'
    y['spec']['aws'][sub].update(block)
    if status is not None:
        y['status'] = {'aws': {'upgrade': status}}
    return y


def up(out):
    return out['xr']['status']['aws']['upgrade']


# --- RDS instance: in place ------------------------------------------------------------------------------------------

def test_instance_upgrade_waits_for_the_window(clock):
    x = d.xr()
    out = d.ok(run(bump(x, '17.2', allowMajorVersionUpgrade=True), d.DB, observed=running(x, '16.4'), cluster=d.CLUSTER))
    assert d.fp(out, 'instance')['engineVersion'] == '16.4'
    assert d.fp(out, 'parameter-group')['family'] == 'postgres16'
    assert 'parameter-group-postgres17' not in out['resources']
    st = up(out)
    assert st['state'] == 'Waiting' and st['from'] == '16.4' and st['to'] == '17.2' and st['window'] == WINDOW


def test_instance_upgrades_in_the_window_with_a_new_parameter_group(clock):
    x = d.xr()
    clock(INSIDE)
    out = d.ok(run(bump(x, '17.2', allowMajorVersionUpgrade=True), d.DB, observed=running(x, '16.4'), cluster=d.CLUSTER))
    inst = d.fp(out, 'instance')
    assert inst['engineVersion'] == '17.2' and inst['applyImmediately'] is True and inst['allowMajorVersionUpgrade'] is True
    assert d.fp(out, 'parameter-group-postgres17')['family'] == 'postgres17'
    assert inst['parameterGroupName'] == 'example-orders-postgres17'
    assert d.fp(out, 'parameter-group')['family'] == 'postgres16'  # still used until the upgrade is done
    assert up(out)['state'] == 'Upgrading'


def test_instance_major_upgrade_needs_allow_major(clock):
    x = d.xr()
    clock(INSIDE)
    out = d.ok(run(bump(x, '17.2'), d.DB, observed=running(x, '16.4'), cluster=d.CLUSTER))
    assert d.fp(out, 'instance')['engineVersion'] == '16.4'
    assert up(out)['state'] == 'Failed' and 'allowMajorVersionUpgrade: true' in up(out)['message']


def test_minor_upgrade_needs_no_allow_major(clock):
    x = d.xr()
    clock(INSIDE)
    out = d.ok(run(bump(x, '16.6'), d.DB, observed=running(x, '16.4'), cluster=d.CLUSTER))
    assert d.fp(out, 'instance')['engineVersion'] == '16.6' and up(out)['state'] == 'Upgrading'
    assert set(k for k in out['resources'] if k.startswith('parameter-group')) == {'parameter-group'}


def test_started_upgrade_continues_after_the_window(clock):
    x = d.xr()
    y = bump(x, '17.2', {'to': '17.2', 'strategy': 'InPlace', 'state': 'Upgrading'}, allowMajorVersionUpgrade=True)
    out = d.ok(run(y, d.DB, observed=running(x, '16.4'), cluster=d.CLUSTER))
    assert d.fp(out, 'instance')['engineVersion'] == '17.2' and d.fp(out, 'instance')['applyImmediately'] is True


def test_done_when_aws_runs_the_target_and_old_group_goes(clock):
    x = d.xr()
    clock(INSIDE)
    y = bump(x, '17.2', allowMajorVersionUpgrade=True)
    upgrading = run(y, d.DB, observed=running(x, '16.4'), cluster=d.CLUSTER)
    y['status'] = {'aws': {'upgrade': up(upgrading)}}
    out = d.ok(run(y, d.DB, observed=d.live(upgrading, {'engineVersionActual': '17.2', 'maintenanceWindow': WINDOW}),
                   cluster=d.CLUSTER))
    assert up(out)['state'] == 'Done' and up(out)['message'] == 'running 17.2'
    assert 'parameter-group' not in out['resources'] and d.fp(out, 'instance')['parameterGroupName'] == 'example-orders-postgres17'


def test_apply_immediately_skips_the_window(clock):
    x = d.xr()
    out = d.ok(run(bump(x, '16.6', applyImmediately=True), d.DB, observed=running(x, '16.4'), cluster=d.CLUSTER))
    assert d.fp(out, 'instance')['engineVersion'] == '16.6' and 'upgrade' not in out['xr']['status'].get('aws', {})


def test_new_database_is_created_on_the_target():
    out = d.ok(d.render(bump(d.xr(), '17.2')))
    assert d.fp(out, 'instance')['engineVersion'] == '17.2'


# --- Aurora: blue/green ----------------------------------------------------------------------------------------------

def aurora(**block):
    return d.xr('aurora', block={'clusterParameterGroup': {'family': 'aurora-postgresql16', 'parameters': [
        {'name': 'rds.logical_replication', 'value': '1', 'applyMethod': 'pending-reboot'}]}, **block})


def target(x):
    """x moved to 17.4 with the cluster parameter group's family to match."""
    y = bump(x, '17.4')
    y['spec']['aws']['aurora']['clusterParameterGroup']['family'] = 'aurora-postgresql17'
    return y


def bgd(status, source=ARN):
    return {'BlueGreenDeployments': [{'BlueGreenDeploymentIdentifier': BG, 'Status': status, 'Source': source}]}


def test_blue_green_is_created_before_the_window(clock, rds):
    x = aurora()
    observed = running(x, '16.4')
    y = target(x)
    first = run(y, d.DB, observed=observed, cluster=d.CLUSTER)  # creates the aurora-postgresql17 group; not ready yet
    assert up(first)['state'] == 'Preparing' and 'blueGreenId' not in up(first)
    assert d.fp(first, 'cluster-parameter-group-aurora-postgresql17')['family'] == 'aurora-postgresql17'
    assert d.fp(first, 'cluster')['dbClusterParameterGroupName'] == 'example-catalog'  # still the 16 group
    assert d.fp(first, 'cluster')['engineVersion'] == '16.4'

    rds.add_response('describe_blue_green_deployments', {'BlueGreenDeployments': []},
                     {'Filters': [{'Name': 'source', 'Values': [ARN]}]})
    rds.add_response('create_blue_green_deployment', {'BlueGreenDeployment': {
        'BlueGreenDeploymentIdentifier': BG, 'Status': 'PROVISIONING'}}, {
        'BlueGreenDeploymentName': 'example-catalog-to-17-4', 'Source': ARN, 'TargetEngineVersion': '17.4',
        'TargetDBClusterParameterGroupName': 'example-catalog-aurora-postgresql17', 'Tags': ANY})
    out = d.ok(run(y, d.DB, observed=d.live(first, {'engineVersionActual': '16.4', 'arn': ARN}), cluster=d.CLUSTER))
    st = up(out)
    assert st['state'] == 'Preparing' and st['blueGreenId'] == BG and st['strategy'] == 'BlueGreen'
    assert d.fp(out, 'cluster')['engineVersion'] == '16.4'


def ready_observed(x):
    y = target(x)
    first = run(y, d.DB, observed=running(x, '16.4'), cluster=d.CLUSTER)
    return y, d.live(first, {'engineVersionActual': '16.4', 'arn': ARN, 'preferredMaintenanceWindow': WINDOW})


def test_green_ready_waits_then_switches_over_in_the_window(clock, rds):
    y, observed = ready_observed(aurora())
    y['status'] = {'aws': {'upgrade': {'to': '17.4', 'strategy': 'BlueGreen', 'state': 'Preparing', 'blueGreenId': BG}}}
    rds.add_response('describe_blue_green_deployments', bgd('AVAILABLE'), {'BlueGreenDeploymentIdentifier': BG})
    out = d.ok(run(y, d.DB, observed=observed, cluster=d.CLUSTER))
    assert up(out)['state'] == 'Ready'

    clock(INSIDE)
    rds.add_response('describe_blue_green_deployments', bgd('AVAILABLE'), {'BlueGreenDeploymentIdentifier': BG})
    rds.add_response('switchover_blue_green_deployment', {'BlueGreenDeployment': {'Status': 'SWITCHOVER_IN_PROGRESS'}},
                     {'BlueGreenDeploymentIdentifier': BG})
    out = d.ok(run(y, d.DB, observed=observed, cluster=d.CLUSTER))
    assert up(out)['state'] == 'Upgrading' and d.fp(out, 'cluster')['engineVersion'] == '16.4'


def test_blue_green_failure_is_reported(clock, rds):
    y, observed = ready_observed(aurora())
    y['status'] = {'aws': {'upgrade': {'to': '17.4', 'strategy': 'BlueGreen', 'state': 'Preparing', 'blueGreenId': BG}}}
    rds.add_response('describe_blue_green_deployments', {'BlueGreenDeployments': [{
        'BlueGreenDeploymentIdentifier': BG, 'Status': 'INVALID_CONFIGURATION', 'StatusDetails': 'logical replication off'}]})
    out = d.ok(run(y, d.DB, observed=observed, cluster=d.CLUSTER))
    assert up(out)['state'] == 'Failed' and 'logical replication off' in up(out)['message']


def test_switchover_done_deletes_the_record_and_tracks_the_old_cluster(clock, rds):
    y, observed = ready_observed(aurora(upgrade={'oldCluster': 'Expire', 'keepFor': '2d'}))
    y['status'] = {'aws': {'upgrade': {'to': '17.4', 'strategy': 'BlueGreen', 'state': 'Upgrading', 'blueGreenId': BG}}}
    rds.add_response('describe_blue_green_deployments', bgd('SWITCHOVER_COMPLETED', ARN + '-old1'))
    rds.add_response('delete_blue_green_deployment', {}, {'BlueGreenDeploymentIdentifier': BG})
    out = d.ok(run(y, d.DB, observed=observed, cluster=d.CLUSTER))
    st = up(out)
    assert st['state'] == 'Done' and 'blueGreenId' not in st
    assert st['oldCluster'] == {'name': 'example-catalog-old1', 'policy': 'Expire', 'state': 'Retained',
                                'deleteAfter': '2026-12-16T00:31:00Z'}
    assert 'cluster-parameter-group' in out['resources']  # the old cluster still uses the 16 group

    y['status'] = {'aws': {'upgrade': st}}  # the next reconcile follows the switched-over cluster; no AWS calls
    out = d.ok(run(y, d.DB, observed=observed, cluster=d.CLUSTER))
    assert up(out) == st and d.fp(out, 'cluster')['engineVersion'] == '17.4'
    assert d.fp(out, 'cluster')['dbClusterParameterGroupName'] == 'example-catalog-aurora-postgresql17'


def test_old_cluster_is_deleted_members_first(clock, rds):
    y, observed = ready_observed(aurora(upgrade={'oldCluster': 'Delete'}))
    old = {'name': 'example-catalog-old1', 'policy': 'Delete', 'state': 'Retained'}
    observed = {k: v for k, v in observed.items()}
    y['status'] = {'aws': {'upgrade': {'to': '17.4', 'strategy': 'BlueGreen', 'state': 'Done', 'oldCluster': old}}}
    obs17 = {k: copy.deepcopy(v) for k, v in observed.items()}
    obs17['cluster']['status']['atProvider']['engineVersionActual'] = '17.4'
    rds.add_response('describe_db_clusters', {'DBClusters': [{
        'DBClusterIdentifier': 'example-catalog-old1', 'DeletionProtection': True, 'Status': 'available',
        'DBClusterMembers': [{'DBInstanceIdentifier': 'example-catalog-one-old1'}]}]}, {'DBClusterIdentifier': 'example-catalog-old1'})
    rds.add_response('modify_db_cluster', {}, {'DBClusterIdentifier': 'example-catalog-old1', 'DeletionProtection': False,
                                              'ApplyImmediately': True})
    rds.add_response('delete_db_instance', {}, {'DBInstanceIdentifier': 'example-catalog-one-old1'})
    out = d.ok(run(y, d.DB, observed=obs17, cluster=d.CLUSTER))
    assert up(out)['oldCluster']['state'] == 'Deleting'

    y['status'] = {'aws': {'upgrade': up(out)}}
    rds.add_response('describe_db_clusters', {'DBClusters': [{
        'DBClusterIdentifier': 'example-catalog-old1', 'Status': 'available', 'DBClusterMembers': []}]})
    rds.add_response('delete_db_cluster', {}, {'DBClusterIdentifier': 'example-catalog-old1', 'SkipFinalSnapshot': False,
                                              'FinalDBSnapshotIdentifier': 'final-example-catalog-old1-2026-12-14'})
    out = d.ok(run(y, d.DB, observed=obs17, cluster=d.CLUSTER))
    assert up(out)['oldCluster']['state'] == 'Deleting'

    y['status'] = {'aws': {'upgrade': up(out)}}
    rds.add_client_error('describe_db_clusters', 'DBClusterNotFoundFault', 'gone')
    out = d.ok(run(y, d.DB, observed=obs17, cluster=d.CLUSTER))
    assert up(out)['oldCluster']['state'] == 'Deleted'
    assert 'cluster-parameter-group' not in out['resources']  # nothing uses the 16 group any more


def test_kept_old_cluster_keeps_its_group_observe_only(clock):
    y, observed = ready_observed(aurora(upgrade={'oldCluster': 'Keep'}))
    obs17 = {k: copy.deepcopy(v) for k, v in observed.items()}
    obs17['cluster']['status']['atProvider']['engineVersionActual'] = '17.4'
    y['status'] = {'aws': {'upgrade': {'to': '17.4', 'strategy': 'BlueGreen', 'state': 'Done',
                                       'oldCluster': {'name': 'example-catalog-old1', 'policy': 'Keep', 'state': 'Kept'}}}}
    out = d.ok(run(y, d.DB, observed=obs17, cluster=d.CLUSTER))
    assert out['resources']['cluster-parameter-group']['spec']['managementPolicies'] == ['Observe']
    assert out['resources']['cluster-parameter-group-aurora-postgresql17']['spec']['managementPolicies'] != ['Observe']


def test_aurora_in_place_strategy(clock):
    x = aurora(upgrade={'strategy': 'InPlace'}, allowMajorVersionUpgrade=True)
    clock(INSIDE)
    out = d.ok(run(target(x), d.DB, observed=running(x, '16.4'), cluster=d.CLUSTER))
    cl = d.fp(out, 'cluster')
    assert cl['engineVersion'] == '17.4' and cl['applyImmediately'] is True
    assert cl['dbClusterParameterGroupName'] == 'example-catalog-aurora-postgresql17'
    assert d.fp(out, 'instance-one')['engineVersion'] == '17.4'
    assert up(out)['state'] == 'Upgrading' and up(out)['strategy'] == 'InPlace'
