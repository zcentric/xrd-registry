"""Engine version upgrades in the maintenance window (AWS RDS instance and Aurora).

Design: docs/superpowers/specs/2026-12-13-database-upgrades-design.md. A raised engineVersion is held at the version the
database runs until the window opens:
- InPlace (RDS instances; Aurora with upgrade.strategy InPlace): in the window the MRs get the new version with
  applyImmediately, and keep it until AWS reports it running.
- BlueGreen (Aurora default): the function creates a blue/green deployment at once (the green copy syncs ahead of the
  window), switches over in the window, deletes the deployment record, then handles the old cluster per
  upgrade.oldCluster (Delete / Keep / Expire after keepFor).

plan() is pure (observed state + clock) and picks the version to render; act() makes the AWS calls and publishes
status.aws.upgrade. Cloud errors go to status.aws.upgrade.message; they never fail the XR.
"""
import datetime
import re

from registry.core.base import plain

DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']
WEEK = 7 * 1440
FAILED_BG = ('INVALID_CONFIGURATION', 'SWITCHOVER_FAILED')
DEFAULTS = {'oldCluster': 'Expire', 'keepFor': '7d'}


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def _stamp(t: datetime.datetime) -> str:
    return t.isoformat(timespec='seconds').replace('+00:00', 'Z')


def _client(region: str):
    """boto3 RDS client; credentials from the function pod (IRSA / Pod Identity, or AWS_ENDPOINT_URL locally)."""
    import boto3
    return boto3.client('rds', region_name=region)


def _minute(part: str) -> int:
    d, h, m = part.strip().lower().split(':')
    return DAYS.index(d[:3]) * 1440 + int(h) * 60 + int(m)


def in_window(window: str, now: datetime.datetime) -> bool:
    """True inside an RDS window "ddd:hh24:mi-ddd:hh24:mi" (UTC); handles the Sunday -> Monday wrap."""
    start, end = (_minute(p) for p in window.split('-'))
    t = now.weekday() * 1440 + now.hour * 60 + now.minute
    return (t - start) % WEEK < ((end - start) % WEEK or WEEK)


def _numbers(v) -> tuple:
    return tuple(int(x) for x in re.findall(r'\d+', str(v)))


def newer(target, actual) -> bool:
    """target ("18", "17.5", "8.0.mysql_aurora.3.08.0") is above what runs, compared at target's precision."""
    t, a = _numbers(target), _numbers(actual)
    return bool(t and a) and t > a[:len(t)]


def _duration(text: str) -> datetime.timedelta:
    n, unit = int(text[:-1]), text[-1]
    return datetime.timedelta(days=n) if unit == 'd' else datetime.timedelta(hours=n)


def observed(c, key: str) -> dict:
    """The observed composed resource `key` as a plain dict ({} when absent)."""
    for n, o in c.request.observed.resources:
        if n == key:
            return plain(o.resource) or {}
    return {}


def versioned(c, key: str, base: str, field: str, value) -> tuple[str, str]:
    """(resource key, name) for a group whose immutable forProvider `field` (family, majorEngineVersion) is `value`.

    The observed group with that value keeps its key and name; a new value gets the base key when free, else
    "<key>-<value>" / "<base>-<value>", so an upgrade creates the new group next to the one still in use."""
    taken = []
    for n, o in c.request.observed.resources:
        if n == key or n.startswith(key + '-'):
            o = plain(o.resource) or {}
            if str(((o.get('spec') or {}).get('forProvider') or {}).get(field)) == str(value):
                return n, ((o.get('metadata') or {}).get('annotations') or {}).get('crossplane.io/external-name') or base
            taken.append(n)
    if key not in taken:
        return key, base
    slug = re.sub(r'[^a-z0-9-]', '-', str(value).lower())
    return f'{key}-{slug}', f'{base}-{slug}'


def keep_old(c, prefixes: tuple, pending: bool, rec: dict):
    """Old groups (left from an upgrade) stay desired while the upgrade or the old cluster may still use them.

    With oldCluster Keep they stay forever, observe-only, so Crossplane never deletes a group the kept cluster uses."""
    old = rec.get('oldCluster') or {}
    busy = pending or rec.get('state') not in (None, 'Done') or old.get('state') not in (None, 'Deleted')
    if not busy:
        return
    desired = {n for n, _ in c.resources}
    for n, o in c.request.observed.resources:
        if n in desired or not any(n == p or n.startswith(p + '-') for p in prefixes):
            continue
        o = plain(o.resource) or {}
        meta = o.get('metadata') or {}
        c.resources[n] = {**{k: v for k, v in o.items() if k not in ('metadata', 'status')},
                          'metadata': {k: meta[k] for k in ('name', 'labels', 'annotations') if k in meta}}
        if old.get('state') == 'Kept':
            c.observe_only.add(n)


class Plan:
    """What to render: version (engineVersion for the MRs), held (an upgrade waits), plus what act() needs."""

    def __init__(self, c, s, aurora: bool, mr_key: str, is_major):
        self.c, self.s, self.aurora = c, s, aurora
        self.target = s.get('engineVersion')
        self.last = (c.observed_status.get('aws') or {}).get('upgrade') or {}
        mr = observed(c, mr_key)
        self.fp = (mr.get('spec') or {}).get('forProvider') or {}
        self.at = (mr.get('status') or {}).get('atProvider') or {}
        self.actual = self.at.get('engineVersionActual') or self.at.get('engineVersion')
        self.running = self.fp.get('engineVersion') or self.actual
        self.strategy = (s.get('upgrade') or {}).get('strategy') or ('BlueGreen' if aurora else 'InPlace')
        self.window = self.at.get('preferredMaintenanceWindow' if aurora else 'maintenanceWindow') or \
            s.get('preferredMaintenanceWindow' if aurora else 'maintenanceWindow')
        self.pending = bool(self.target and self.actual and newer(self.target, self.actual) and not s.get('applyImmediately'))
        self.major = self.pending and is_major(self.running, self.target)
        self.state = None  # InPlace: the state act() publishes
        self.version = self.target
        if not self.pending:
            return
        last_same = self.last.get('to') == self.target and self.last.get('strategy') == self.strategy
        if self.strategy == 'BlueGreen':
            if not (last_same and self.last.get('state') == 'Done'):  # switched over; the MR reports the old one a bit longer
                self.version = self.running  # the switchover changes the cluster underneath; the MRs follow it
        elif self.major and not s['allowMajorVersionUpgrade']:
            self.version, self.state = self.running, 'Failed'
        elif last_same and self.last.get('state') == 'Upgrading' or self.window and in_window(self.window, _now()):
            self.state = 'Upgrading'
            s['applyImmediately'] = True  # held until AWS runs the new version (a flip back would re-queue it)
            if self.major:
                s['allowMajorVersionUpgrade'] = True
        else:
            self.version, self.state = self.running, 'Waiting'

    @property
    def held(self) -> bool:
        return self.version != self.target


def act(c, p: Plan, region: str, name: str, targets: dict, ready: bool):
    """AWS calls for the plan and status.aws.upgrade. targets: TargetDB(Cluster)ParameterGroupName for blue/green;
    ready: those groups exist (blue/green waits for them)."""
    rec = dict(p.last)
    if rec.get('to') != p.target and p.pending:
        rec = {k: v for k, v in rec.items() if k == 'oldCluster'}  # a new target starts over
    if p.pending:
        rec.update({'from': p.actual, 'to': p.target, 'strategy': p.strategy, 'window': p.window})
    stamp = _stamp(_now())
    try:
        if p.pending and p.strategy == 'InPlace':
            if rec.get('state') != p.state:
                rec['since'] = stamp
            rec['state'] = p.state
            rec['message'] = {
                'Waiting': f'upgrade to {p.target} waits for the maintenance window {p.window or "(not reported yet)"}',
                'Upgrading': f'upgrading in place to {p.target} (started in the window {p.window})',
                'Failed': f'{p.running} -> {p.target} is a major version upgrade: set spec.aws.'
                          f'{"aurora" if p.aurora else "instance"}.allowMajorVersionUpgrade: true'}[p.state]
        elif p.pending and p.held and not c.requirements_pending:  # not held: switched over, MR catching up
            _blue_green(c, p, rec, region, name, targets, ready, stamp)
        elif not p.pending and rec.get('state') not in (None, 'Done'):  # AWS runs the target (or it was reverted)
            if not rec.get('blueGreenId'):
                rec.update(state='Done', since=stamp, message=f'running {p.actual}')
            elif not c.requirements_pending:
                _finish(c, p, rec, region, name, stamp)
        if rec.get('oldCluster') and not c.requirements_pending:
            _old_cluster(c, rec, region, stamp)
    except Exception as e:  # botocore errors; never fail the XR
        from botocore.exceptions import BotoCoreError, ClientError
        if not isinstance(e, (BotoCoreError, ClientError)):
            raise
        rec['message'] = f'{rec.get("state") or "upgrade"}: {e}'
    if rec:
        c.status.aws['upgrade'] = rec
    return rec


def _find(rds, bg_id, arn):
    if bg_id:
        try:
            return rds.describe_blue_green_deployments(BlueGreenDeploymentIdentifier=bg_id)['BlueGreenDeployments'][0]
        except rds.exceptions.BlueGreenDeploymentNotFoundFault:
            return None
    if not arn:
        return None
    found = rds.describe_blue_green_deployments(Filters=[{'Name': 'source', 'Values': [arn]}])['BlueGreenDeployments']
    return next((b for b in found if b.get('Status') != 'DELETING'), None)


def _blue_green(c, p, rec, region, name, targets, ready, stamp):
    arn = p.at.get('arn')
    if not rec.get('blueGreenId') and not (arn and ready):
        rec.update(state='Preparing', message='waiting for the cluster and the target parameter groups')
        return
    rds = _client(region)
    bg = _find(rds, rec.get('blueGreenId'), arn)
    if bg is None:
        params = {'BlueGreenDeploymentName': re.sub(r'[^a-zA-Z0-9-]', '-', f'{name}-to-{p.target}')[:60].strip('-'),
                  'Source': arn, 'TargetEngineVersion': p.target,
                  'Tags': [{'Key': k, 'Value': v} for k, v in c.tags.items()]}
        if targets.get('cluster'):
            params['TargetDBClusterParameterGroupName'] = targets['cluster']
        if targets.get('db'):
            params['TargetDBParameterGroupName'] = targets['db']
        bg = rds.create_blue_green_deployment(**params)['BlueGreenDeployment']
        rec.update(blueGreenId=bg['BlueGreenDeploymentIdentifier'], since=stamp)
    rec['blueGreenId'] = bg['BlueGreenDeploymentIdentifier']
    status = bg.get('Status')
    if status in FAILED_BG:
        rec.update(state='Failed', message=f'blue/green {status}: {bg.get("StatusDetails") or "see the RDS console"}')
    elif status == 'AVAILABLE' and p.window and in_window(p.window, _now()):
        rds.switchover_blue_green_deployment(BlueGreenDeploymentIdentifier=rec['blueGreenId'])
        rec.update(state='Upgrading', since=stamp, message=f'switching over to {p.target} in the window {p.window}')
    elif status == 'AVAILABLE':
        rec.update(state='Ready', message=f'green copy on {p.target} is ready; switchover in the maintenance window '
                                          f'{p.window or "(not reported yet)"}')
    elif status == 'SWITCHOVER_COMPLETED':
        _finish(c, p, rec, region, name, stamp, rds, bg)
    elif status == 'SWITCHOVER_IN_PROGRESS':
        rec.update(state='Upgrading', message=f'switching over to {p.target}')
    else:
        rec.update(state='Preparing', message=f'creating the green copy on {p.target} ({status})')


def _finish(c, p, rec, region, name, stamp, rds=None, bg=None):
    """After the switchover: delete the deployment record (the clusters stay) and start tracking the old cluster."""
    rds = rds or _client(region)
    bg = bg or _find(rds, rec['blueGreenId'], None)
    if bg is not None and bg.get('Status') != 'SWITCHOVER_COMPLETED':
        return
    if bg is not None:
        rds.delete_blue_green_deployment(BlueGreenDeploymentIdentifier=rec['blueGreenId'])
    up = p.s.get('upgrade') or {}
    policy = up.get('oldCluster') or DEFAULTS['oldCluster']
    old = _old_name(rds, name, bg)
    if old:
        rec['oldCluster'] = {'name': old, 'policy': policy, 'state': 'Kept' if policy == 'Keep' else 'Retained',
                             **({'deleteAfter': _stamp(_now() + _duration(up.get('keepFor') or DEFAULTS['keepFor']))}
                                if policy == 'Expire' else {})}
    rec.pop('blueGreenId', None)
    rec.update(state='Done', since=stamp, message=f'switched over to {rec.get("to")}' + (f'; old cluster {old}' if old else ''))


def _old_name(rds, name, bg):
    """The renamed blue cluster: the deployment's source when it was renamed, else the newest "<name>-old<n>"."""
    src = ((bg or {}).get('Source') or '').rsplit(':', 1)[-1]
    if src and src != name:
        return src
    for n in range(9, 0, -1):
        try:
            rds.describe_db_clusters(DBClusterIdentifier=f'{name}-old{n}')
            return f'{name}-old{n}'
        except rds.exceptions.DBClusterNotFoundFault:
            continue
    return None


def _old_cluster(c, rec, region, stamp):
    """Delete the old cluster when its policy says so: Delete at once, Expire after deleteAfter; Keep is forgotten."""
    old = rec['oldCluster']
    if old['state'] in ('Kept', 'Deleted'):
        return
    if old['policy'] == 'Expire' and stamp < old['deleteAfter']:
        return
    rds = _client(region)
    try:
        cl = rds.describe_db_clusters(DBClusterIdentifier=old['name'])['DBClusters'][0]
    except rds.exceptions.DBClusterNotFoundFault:
        old['state'] = 'Deleted'
        return
    old['state'] = 'Deleting'
    if cl.get('DeletionProtection'):
        rds.modify_db_cluster(DBClusterIdentifier=old['name'], DeletionProtection=False, ApplyImmediately=True)
    members = cl.get('DBClusterMembers') or []
    for m in members:
        try:
            rds.delete_db_instance(DBInstanceIdentifier=m['DBInstanceIdentifier'])
        except rds.exceptions.InvalidDBInstanceStateFault:
            pass  # already deleting
    if not members and cl.get('Status') != 'deleting':
        force = c.deletion_policy == 'Force'
        rds.delete_db_cluster(DBClusterIdentifier=old['name'], SkipFinalSnapshot=force,
                              **({} if force else {'FinalDBSnapshotIdentifier': f'final-{old["name"]}-{stamp[:10]}'}))
