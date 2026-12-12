#!/usr/bin/env python3
"""Check XRD IAM policies against AWS's machine-readable IAM reference.

Usage:
  hack/iamcheck.py xrds/*/iam/*.json         # downloads the reference (network), caches it in $IAMCHECK_CACHE

Reports, per statement:
  - action patterns that match no AWS action;
  - actions that touch none of the statement's resources (the grant does nothing);
  - condition keys an action does not support on those resources. In an Allow that means the
    action is never allowed; in a Deny, the deny never applies.
The reference is https://servicereference.us-east-1.amazonaws.com (actions, resource ARN
formats, condition keys). aws-emulator does not evaluate IAM, so this is the only check the
policies get before real AWS.
"""
import fnmatch
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

REF = 'https://servicereference.us-east-1.amazonaws.com/v1/{0}/{0}.json'
CACHE = Path(os.environ.get('IAMCHECK_CACHE', Path.home() / '.cache' / 'iamcheck'))
GLOBAL = re.compile(r'^aws:(PrincipalTag|PrincipalArn|PrincipalAccount|SourceIp|SecureTransport|CalledVia.*)')


def service(name: str) -> dict:
    path = CACHE / f'{name}.json'
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_bytes(urllib.request.urlopen(REF.format(name), timeout=30).read())
    d = json.loads(path.read_text())
    return {'actions': {a['Name']: a for a in d['Actions']}, 'resources': {r['Name']: r for r in d['Resources']}}


def listify(v) -> list:
    return v if isinstance(v, list) else [v]


def arn_regex(fmt: str) -> re.Pattern:
    return re.compile('^' + re.sub(r'\\\$\\\{[^}]*\\\}', '.+', re.escape(fmt)) + '$')


def types_for(svc: dict, resources: list[str]) -> set[str] | None:
    """Resource types the statement's Resource patterns can name; None = any ("*")."""
    if '*' in resources:
        return None
    out = set()
    for pattern in resources:
        sample = pattern.replace('*', 'x')  # a concrete ARN the pattern matches
        out |= {name for name, r in svc['resources'].items()
                if any(arn_regex(f).match(sample) for f in r.get('ARNFormats', []))}
    return out


def generic(key: str) -> str:
    return re.sub(r'^(aws:(?:Request|Resource)Tag|[a-z0-9-]+:[A-Za-z]+Tag)/.+$', r'\1/${TagKey}', key)


def check_statement(st: dict, services: dict) -> list[str]:
    problems = []
    sid = st.get('Sid', '?')
    keys = {generic(k) for op in (st.get('Condition') or {}).values() for k in op}
    for pattern in listify(st['Action']):
        prefix, _, name_pat = pattern.partition(':')
        svc = services[prefix]
        names = [n for n in svc['actions'] if fnmatch.fnmatchcase(n, name_pat)]
        if not names:
            problems.append(f'{sid}: {pattern} matches no action')
            continue
        types = types_for(svc, listify(st['Resource']))
        for n in names:
            a = svc['actions'][n]
            touched = {r['Name'] for r in a.get('Resources') or []}
            if types is not None and touched and not touched & types:
                problems.append(f'{sid}: {prefix}:{n} acts on {sorted(touched)}, none of them in Resource')
                continue
            relevant = touched if types is None or not touched else touched & types
            supported = set(a.get('ActionConditionKeys') or [])
            for r in relevant:
                supported |= set(svc['resources'].get(r, {}).get('ConditionKeys') or [])
            for k in keys:
                if k.startswith('aws:') and k not in ('aws:RequestTag/${TagKey}', 'aws:ResourceTag/${TagKey}', 'aws:TagKeys'):
                    continue  # global key (aws:SourceIp …) applies to every action
                if k not in supported:
                    problems.append(f'{sid}: {prefix}:{n} does not support {k} on {sorted(relevant) or "its resources"}')
    return problems


def main(paths: list[str]) -> int:
    failed = 0
    for path in paths:
        policy = json.loads(Path(path).read_text())
        prefixes = {a.split(':')[0] for st in policy['Statement'] for a in listify(st['Action'])}
        services = {p: service(p) for p in prefixes}
        problems = [p for st in policy['Statement'] for p in check_statement(st, services)]
        print(f'{path}: ' + ('ok' if not problems else f'{len(problems)} problem(s)'))
        for p in problems:
            print('  ' + p)
        failed += bool(problems)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
