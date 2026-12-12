"""spec.applyUpdatesInMaintenanceWindow: apply pending updates while the maintenance window is open.

Design: docs/superpowers/specs/2026-12-12-cache-maintenance-updates-design.md. Runs on every reconcile inside
the window, after requirements are fetched. Cloud errors go to status.maintenance.message; they never fail the XR.
"""
import datetime

from registry.core.base import plain

from .common import DAYS

WEEK = 7 * 24 * 60
PENDING = ['not-applied', 'stopped']


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def in_window(mw: dict, now: datetime.datetime) -> bool:
    """True during the one-hour window {day, startTime: "HH:MM"} (UTC); handles the Sunday -> Monday wrap."""
    h, m = (int(x) for x in mw['startTime'].split(':'))
    start = DAYS.index(mw['day']) * 1440 + h * 60 + m
    t = now.weekday() * 1440 + now.hour * 60 + now.minute
    return (t - start) % WEEK < 60


def _due(c) -> str | None:
    """The timestamp to record when the option is on, we are in the window and this pass is final; else None."""
    if not c.effective.get('applyUpdatesInMaintenanceWindow') or c.requirements_pending:
        return None
    now = _now()
    if not in_window(c.effective['maintenanceWindow'], now):
        return None
    return now.isoformat(timespec='seconds').replace('+00:00', 'Z')


def _publish(c, **fields):
    """status.maintenance: previous fields, updated with `fields` (outside the window: republished as-is)."""
    st = {**(c.observed_status.get('maintenance') or {}), **{k: v for k, v in fields.items() if v is not None}}
    if st:
        c.status.maintenance = st


def _client(service: str, region: str):
    """boto3 client; credentials from the function pod (IRSA, or AWS_ENDPOINT_URL locally)."""
    import boto3
    return boto3.client(service, region_name=region)


def aws(c, region: str, replication_group: str | None = None, cluster: str | None = None):
    """Apply every pending ElastiCache service update to the replication group (or standalone cluster)."""
    if not c.effective.get('applyUpdatesInMaintenanceWindow'):
        return
    stamp = _due(c)
    target = {'ReplicationGroupIds': [replication_group]} if replication_group else \
        {'CacheClusterIds': [cluster]} if cluster else None
    if stamp is None or target is None:  # outside the window, or not created yet
        return _publish(c)
    from botocore.exceptions import BotoCoreError, ClientError
    try:
        ec = _client('elasticache', region)
        actions = ec.describe_update_actions(**target, ServiceUpdateStatus=['available'],
                                             UpdateActionStatus=PENDING, MaxRecords=100)['UpdateActions']
        names = sorted({a['ServiceUpdateName'] for a in actions})
        failed = []
        for name in names:
            failed += ec.batch_apply_update_action(**target, ServiceUpdateName=name).get('UnprocessedUpdateActions') or []
    except (BotoCoreError, ClientError) as e:
        return _publish(c, lastChecked=stamp, message=f'applying updates failed: {e}')
    if failed:
        why = '; '.join(f'{f.get("ServiceUpdateName")}: {f.get("ErrorMessage")}' for f in failed)
        return _publish(c, lastChecked=stamp, message=f'some updates were not applied: {why}')
    if not names:
        return _publish(c, lastChecked=stamp, message='no pending updates')
    _publish(c, lastChecked=stamp, applied=names, message=f'applied {", ".join(names)} at {stamp}')


def _redis_versions(project: str, region: str, name: str) -> list[str]:
    """Memorystore for Redis instances.get: the MR does not report availableMaintenanceVersions."""
    from registry.xrds.networklookup.gcp import _get
    url = f'https://redis.googleapis.com/v1/projects/{project}/locations/{region}/instances/{name}'
    return (_get(url, scope='https://www.googleapis.com/auth/cloud-platform') or {}).get('availableMaintenanceVersions') or []


def gcp(c, product: str, s: dict, r, project: str | None, region: str | None):
    """Set forProvider.maintenanceVersion to the newest available version (GCP applies it at once)."""
    if not c.effective.get('applyUpdatesInMaintenanceWindow') or product == 'memcache':
        return  # Memcached has no self-service versions; Google applies its scheduled maintenance anyway
    if s.get('maintenanceVersion'):
        return _publish(c)  # the consumer picked a version: leave it alone
    ap = plain(r.observed.status.atProvider) or {}
    version = (c.observed_status.get('maintenance') or {}).get('applied')
    version = version if isinstance(version, str) else None
    stamp = _due(c)
    if stamp is not None and ap.get('id'):
        from registry.xrds.networklookup.gcp import GCPError
        try:
            available = ap.get('availableMaintenanceVersions') if product != 'redis' else \
                _redis_versions(project, region, c.effective['name'])
        except GCPError as e:
            _publish(c, lastChecked=stamp, message=f'reading maintenance versions failed: {e}')
        else:
            current = ap.get('maintenanceVersion') or ap.get('effectiveMaintenanceVersion')
            newest = max(available or [], default=None)
            if newest and newest != current:
                version = newest
                _publish(c, lastChecked=stamp, applied=newest, message=f'applying maintenance version {newest} at {stamp}')
            else:
                _publish(c, lastChecked=stamp, message='no newer maintenance version')
    else:
        _publish(c)
    if version:
        r.spec.forProvider.maintenanceVersion = version
