"""Rate-limited lookup loop shared by every cloud (AGENTS.md "Data sources and dependencies")."""
import datetime
import json

CHECK_INTERVAL = 300  # seconds


class NotExactlyOne(Exception):
    pass


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def _publish(c, cloud: str, status: dict):
    for key in ('found', 'message', 'lastChecked', 'query', cloud):
        if key in status:
            c.status[key] = status[key]
    c.ready = bool(status.get('found'))


def poll(c, cloud: str, query: dict, lookup, errors: tuple, describe):
    """Run `lookup()` at most once per CHECK_INTERVAL for an unchanged `query`; publish status.<cloud>.

    `errors` are transient cloud errors (the last good result is kept); `describe(result)` names what was found."""
    query = json.dumps(query, sort_keys=True)
    prev = c.observed_status
    now = _now()
    try:
        last = datetime.datetime.fromisoformat(prev['lastChecked'])
    except (KeyError, TypeError, ValueError):
        last = None
    if prev.get('query') == query and last and (now - last).total_seconds() < CHECK_INTERVAL:
        return _publish(c, cloud, prev)  # rate-limited: republish every field unchanged

    if c.requirements_pending:
        return  # Crossplane calls again with them; don't query the cloud for a pass that is thrown away
    stamp = now.isoformat(timespec='seconds').replace('+00:00', 'Z')
    try:
        result = lookup()
    except NotExactlyOne as e:
        return _publish(c, cloud, {'found': False, 'message': str(e), 'lastChecked': stamp, 'query': query, cloud: {}})
    except errors as e:
        if prev.get('query') == query and prev.get('found'):
            # transient cloud error: keep serving the last good result; lastChecked unchanged so we retry
            return _publish(c, cloud, {**prev, 'message': f'lookup failed, keeping result from {prev["lastChecked"]}: {e}'})
        return _publish(c, cloud, {'found': False, 'message': f'lookup failed: {e}', 'query': query, cloud: {}})
    _publish(c, cloud, {'found': True, 'message': f'Found {describe(result)}', 'lastChecked': stamp, 'query': query, cloud: result})
