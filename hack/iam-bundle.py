#!/usr/bin/env python3
"""Bundle every XRD's AWS permissions into policies for one provider role and one function role.

Usage:
  hack/iam-bundle.py <out-dir>        # writes provider-N.json and function.json

Provider: every xrds/*/iam/provider-policy.json. Function: every xrds/*/iam/function-policy.json plus
the ```json block under "## Function permissions" in each IAM.md (the lookups). Sids get the XRD name
as prefix (they repeat across XRDs), identical statements are kept once, and statements are packed
into managed policies under AWS's 6144-character limit (whitespace not counted).
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIMIT = 6144 - 200  # headroom for the policy envelope


def size(doc) -> int:
    return len(json.dumps(doc, separators=(',', ':')))


def statements(xrd: Path, doc: dict):
    prefix = xrd.name.capitalize()
    for i, s in enumerate(doc['Statement']):
        s = dict(s)
        s['Sid'] = prefix + re.sub(r'[^A-Za-z0-9]', '', s.get('Sid', f'S{i}'))
        yield s


def pack(stmts):
    seen, unique = set(), []
    for s in stmts:
        key = json.dumps({k: v for k, v in s.items() if k != 'Sid'}, sort_keys=True)
        if key not in seen:
            seen.add(key)
            unique.append(s)
    policies = []
    for s in sorted(unique, key=size, reverse=True):  # first-fit decreasing
        if size(s) > LIMIT:
            sys.exit(f'statement {s["Sid"]} alone exceeds the managed policy limit')
        for p in policies:
            if size(p) + size(s) <= LIMIT:
                p['Statement'].append(s)
                break
        else:
            policies.append({'Version': '2012-10-17', 'Statement': [s]})
    return policies


def main(out: Path):
    xrds = sorted(p for p in (ROOT / 'xrds').iterdir() if p.is_dir() and not p.name.startswith('_'))
    provider, function = [], []
    for x in xrds:
        f = x / 'iam' / 'provider-policy.json'
        if f.exists():
            provider += statements(x, json.loads(f.read_text()))
        f = x / 'iam' / 'function-policy.json'
        if f.exists():
            function += statements(x, json.loads(f.read_text()))
        doc = (x / 'IAM.md').read_text() if (x / 'IAM.md').exists() else ''
        m = re.search(r'## Function permissions.*?```json\n(.*?)```', doc, re.S)
        if m and not (x / 'iam' / 'function-policy.json').exists():
            function += statements(x, json.loads(m.group(1)))
    out.mkdir(parents=True, exist_ok=True)
    for i, p in enumerate(pack(provider), 1):
        (out / f'provider-{i}.json').write_text(json.dumps(p, indent=2) + '\n')
    fn = pack(function)
    assert len(fn) == 1, 'function permissions no longer fit one policy'
    (out / 'function.json').write_text(json.dumps(fn[0], indent=2) + '\n')
    for f in sorted(out.glob('*.json')):
        print(f, size(json.loads(f.read_text())))


if __name__ == '__main__':
    main(Path(sys.argv[1]))
