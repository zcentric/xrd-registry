"""spec.applyUpdatesInMaintenanceWindow on AWS (stubbed ElastiCache) and GCP (MR status / patched Redis API)."""
import datetime

import boto3
import pytest
from botocore.stub import Stubber

import test_cache_gcp_render as g
import test_cache_render as a
from harness import fatal, run
from registry.xrds.cache import maintenance

WINDOW = {'day': 'sunday', 'startTime': '23:30'}
INSIDE = datetime.datetime(2026, 12, 14, 0, 10, tzinfo=datetime.UTC)    # Monday 00:10: the window wrapped
OUTSIDE = datetime.datetime(2026, 12, 14, 0, 31, tzinfo=datetime.UTC)


@pytest.mark.parametrize('now,expected', [(INSIDE, True), (OUTSIDE, False),
                                          (datetime.datetime(2026, 12, 13, 23, 29, tzinfo=datetime.UTC), False),
                                          (datetime.datetime(2026, 12, 13, 23, 30, tzinfo=datetime.UTC), True)])
def test_in_window(now, expected):
    assert maintenance.in_window(WINDOW, now) is expected


@pytest.fixture
def clock(monkeypatch):
    def at(now):
        monkeypatch.setattr(maintenance, '_now', lambda: now)
    at(OUTSIDE)
    return at


@pytest.fixture
def ec(monkeypatch):
    client = boto3.client('elasticache', region_name='us-east-1', aws_access_key_id='x', aws_secret_access_key='x')
    monkeypatch.setattr(maintenance, '_client', lambda service, region: client)
    with Stubber(client) as stub:
        yield stub
        stub.assert_no_pending_responses()


def aws_xr(status=None, **spec):
    x = a.xr(maintenanceWindow=WINDOW, applyUpdatesInMaintenanceWindow=True, **spec)
    if status:
        x['status'] = status
    return x


def live_aws(x):
    return a.live(a.render(x))  # rendered outside the window: no AWS calls


def describe(stub, *names):
    stub.add_response('describe_update_actions', {'UpdateActions': [{'ServiceUpdateName': n} for n in names]}, {
        'ReplicationGroupIds': ['replication-group-id'], 'ServiceUpdateStatus': ['available'],
        'UpdateActionStatus': ['not-applied', 'stopped'], 'MaxRecords': 100})


def test_aws_applies_pending_updates_in_window(clock, ec):
    x = aws_xr()
    observed = live_aws(x)
    clock(INSIDE)
    describe(ec, 'elasticache-20261201-002', 'elasticache-20261101-001')
    for n in ('elasticache-20261101-001', 'elasticache-20261201-002'):
        ec.add_response('batch_apply_update_action', {'ProcessedUpdateActions': [], 'UnprocessedUpdateActions': []},
                        {'ReplicationGroupIds': ['replication-group-id'], 'ServiceUpdateName': n})
    out = run(x, a.CACHE, observed=observed, cluster=a.CLUSTER)  # one call each, though the render takes several passes
    assert not fatal(out)
    st = out['xr']['status']['maintenance']
    assert st['applied'] == ['elasticache-20261101-001', 'elasticache-20261201-002']
    assert st['lastChecked'] == '2026-12-14T00:10:00Z'
    assert a.fp(out, 'replication-group')['autoMinorVersionUpgrade'] == 'true'


def test_aws_outside_window_calls_nothing_and_keeps_status(clock, ec):
    prev = {'lastChecked': '2026-12-07T00:10:00Z', 'applied': ['u1'], 'message': 'applied u1'}
    x = aws_xr({'maintenance': prev})
    out = run(x, a.CACHE, observed=live_aws(x), cluster=a.CLUSTER)
    assert out['xr']['status']['maintenance'] == prev


def test_aws_errors_are_reported_not_fatal(clock, ec):
    x = aws_xr()
    observed = live_aws(x)
    clock(INSIDE)
    describe(ec, 'u1')
    ec.add_response('batch_apply_update_action', {'ProcessedUpdateActions': [], 'UnprocessedUpdateActions': [
        {'ReplicationGroupId': 'replication-group-id', 'ServiceUpdateName': 'u1', 'ErrorType': 'x', 'ErrorMessage': 'busy'}]})
    out = run(x, a.CACHE, observed=observed, cluster=a.CLUSTER)
    assert not fatal(out) and out['xr']['status']['maintenance']['message'] == 'some updates were not applied: u1: busy'

    ec.add_client_error('describe_update_actions', 'AccessDenied', 'no')
    out = run(x, a.CACHE, observed=observed, cluster=a.CLUSTER)
    assert not fatal(out) and 'applying updates failed' in out['xr']['status']['maintenance']['message']


def test_aws_option_off_leaves_auto_minor_upgrade_unset():
    out = a.render(a.xr(maintenanceWindow=WINDOW))
    assert 'autoMinorVersionUpgrade' not in a.fp(out, 'replication-group') and 'maintenance' not in out['xr'].get('status', {})


def test_aws_field_set_by_consumer_wins(clock):
    out = a.render(a.xr({'autoMinorVersionUpgrade': False}, maintenanceWindow=WINDOW, applyUpdatesInMaintenanceWindow=True))
    assert a.fp(out, 'replication-group')['autoMinorVersionUpgrade'] == 'false'


def gcp_observed(x, **at):
    out = g.render(x)
    key = 'cluster' if 'cluster' in out['resources'] else 'instance'
    return {key: {**out['resources'][key], 'status': {'atProvider': {'id': 'x', **at}}}}, key


def gcp_xr(gcp=None, status=None, **spec):
    x = g.xr(gcp, maintenanceWindow=WINDOW, applyUpdatesInMaintenanceWindow=True, **spec)
    if status:
        x['status'] = status
    return x


def test_gcp_valkey_takes_newest_version_in_window_and_keeps_it(clock):
    x = gcp_xr({}, engine='valkey')
    observed, key = gcp_observed(x, maintenanceVersion='20260101_00_00',
                                 availableMaintenanceVersions=['20261101_00_00', '20261201_00_00'])
    clock(INSIDE)
    out = run(x, g.CACHE, observed=observed, cluster=g.CLUSTER)
    assert out['resources'][key]['spec']['forProvider']['maintenanceVersion'] == '20261201_00_00'
    st = out['xr']['status']['maintenance']
    assert st['applied'] == '20261201_00_00'

    clock(OUTSIDE)  # after the window: still the desired version, nothing reverts
    out = run({**x, 'status': {'maintenance': st}}, g.CACHE, observed=observed, cluster=g.CLUSTER)
    assert out['resources'][key]['spec']['forProvider']['maintenanceVersion'] == '20261201_00_00'
    assert out['xr']['status']['maintenance'] == st


def test_gcp_consumer_version_wins(clock):
    x = gcp_xr({'valkey': {'maintenanceVersion': '20260101_00_00'}}, engine='valkey')
    observed, key = gcp_observed(x, availableMaintenanceVersions=['20261201_00_00'])
    clock(INSIDE)
    out = run(x, g.CACHE, observed=observed, cluster=g.CLUSTER)
    assert out['resources'][key]['spec']['forProvider']['maintenanceVersion'] == '20260101_00_00'


def test_gcp_redis_reads_versions_from_api(clock, monkeypatch):
    calls = []
    monkeypatch.setattr(maintenance, '_redis_versions',
                        lambda *args: calls.append(args) or ['20261201_00_00'])
    x = gcp_xr()
    observed, key = gcp_observed(x)
    clock(INSIDE)
    out = run(x, g.CACHE, observed=observed, cluster=g.CLUSTER)
    assert out['resources'][key]['spec']['forProvider']['maintenanceVersion'] == '20261201_00_00'
    assert calls == [('proj-1', 'us-central1', 'example-sessions')]


def test_gcp_memcached_ignores_it(clock):
    clock(INSIDE)  # a Guardrail default must not reject Memcached: nothing to apply, nothing called
    out = g.render(gcp_xr({}, engine='memcached'))
    assert not fatal(out) and 'maintenanceVersion' not in g.only(out)['spec']['forProvider']
