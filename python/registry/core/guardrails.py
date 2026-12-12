"""Guardrail engine. Guardrails are platform-deployed `Guardrail` XRs (see AGENTS.md "Guardrails").

Pure functions on plain dicts so they are unit-testable without Crossplane.
Paths are the consumer's dotted spec paths, e.g. `aws.blockPublicAcls`.
"""
import copy
import re
from dataclasses import dataclass, field

from .deletion import DEFAULT as DEFAULT_DELETION, POLICIES

_MISSING = object()


@dataclass
class Evaluation:
    effective: dict
    deletion_policy: str
    violations: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    invalid: list[str] = field(default_factory=list)
    applied: list[str] = field(default_factory=list)
    exceptions: list[str] = field(default_factory=list)
    locks: dict = field(default_factory=dict)   # enforced locks: path -> (value, guardrail name)

    @property
    def ok(self) -> bool:
        return not (self.violations or self.conflicts or self.invalid)


def flatten(tree: dict, prefix: str = '') -> dict:
    """{'aws': {'a': 1, 'b': {'c': 2}}} -> {'aws.a': 1, 'aws.b.c': 2}. Lists are leaves."""
    out = {}
    for k, v in (tree or {}).items():
        path = f'{prefix}.{k}' if prefix else k
        if isinstance(v, dict) and v:
            out.update(flatten(v, path))
        else:
            out[path] = v
    return out


def get_path(tree: dict, path: str):
    cur = tree
    for part in path.split('.'):
        if not isinstance(cur, dict) or part not in cur:
            return _MISSING
        cur = cur[part]
    return cur


def set_path(tree: dict, path: str, value) -> None:
    parts = path.split('.')
    cur = tree
    for part in parts[:-1]:
        if not isinstance(cur.get(part), dict):
            cur[part] = {}
        cur = cur[part]
    cur[parts[-1]] = copy.deepcopy(value)


def _covered(path: str, keys) -> bool:
    return any(path == k or path.startswith(k + '.') for k in keys)


def _name(g: dict) -> str:
    return (g.get('metadata') or {}).get('name', '<unnamed>')


def _selects(g: dict, ns_labels: dict) -> bool:
    match = ((g['spec'].get('namespaceSelector') or {}).get('matchLabels') or {})
    return all(ns_labels.get(k) == v for k, v in match.items())


def _structural_problems(g: dict) -> list[str]:
    """Problems detectable without the target schema."""
    spec = g.get('spec') or {}
    problems = []
    targets = set(flatten(spec.get('locked'))) | set((spec.get('forbidden') or {}))
    for path, values in (spec.get('forbidden') or {}).items():
        if not isinstance(values, list):
            problems.append(f'forbidden.{path}: must be a list of values')
    dp = spec.get('deletionPolicy') or {}
    for p in (dp.get('allowed') or []) + ([dp['default']] if dp.get('default') else []):
        if p not in POLICIES:
            problems.append(f'deletionPolicy: unknown value {p!r}')
    if dp.get('default') and dp.get('allowed') and dp['default'] not in dp['allowed']:
        problems.append(f'deletionPolicy: default {dp["default"]!r} is not in allowed')
    for exc in spec.get('exceptions') or []:
        en = exc.get('name', '<unnamed>')
        try:
            re.compile((exc.get('match') or {}).get('name', ''))
        except re.error as err:
            problems.append(f'exception {en}: bad regex: {err}')
        for key in exc.get('ignore') or []:
            if key != 'deletionPolicy' and not any(t == key or t.startswith(key + '.') for t in targets):
                problems.append(f'exception {en}: ignore key {key!r} is not in locked or forbidden')
    return problems


def validate(guardrail: dict, target_schema: dict | None) -> list[str]:
    """All problems with a Guardrail. `target_schema` is the target XRD's `spec` openAPI schema."""
    spec = guardrail.get('spec') or {}
    kind = (spec.get('target') or {}).get('kind')
    if target_schema is None:
        return [f'target kind {kind}: no such XRD in the registry']
    problems = _structural_problems(guardrail)
    paths = list(flatten(spec.get('locked'))) + list(flatten(spec.get('defaults'))) + list(spec.get('forbidden') or {})
    for path in paths:
        node = target_schema
        for part in path.split('.'):
            props = node.get('properties') or {}
            if part in props:
                node = props[part]
            elif node.get('additionalProperties') or node.get('x-kubernetes-preserve-unknown-fields'):
                node = node.get('additionalProperties') if isinstance(node.get('additionalProperties'), dict) else {}
            else:
                problems.append(f'unknown path {path} for {kind}')
                break
    return problems


def evaluate(spec: dict, name: str, namespace: str, ns_labels: dict,
             target_kind: str, guardrails: list[dict]) -> Evaluation:
    relevant = sorted((g for g in guardrails
                       if ((g.get('spec') or {}).get('target') or {}).get('kind') == target_kind
                       and _selects(g, ns_labels)), key=_name)
    ev = Evaluation(effective=copy.deepcopy(spec), deletion_policy=DEFAULT_DELETION)
    xr_name = spec.get('name', '')

    locks = ev.locks                  # path -> (value, guardrail)
    as_defaults: dict[str, object] = {}
    forbidden: list[tuple] = []       # (path, values, guardrail)
    dp_allowed: list[tuple] = []      # (set, guardrail)
    dp_default: tuple | None = None

    for g in relevant:
        gname, gspec = _name(g), g['spec']
        status = g.get('status') or {}
        problems = _structural_problems(g) + (
            list(status.get('problems') or ['marked invalid']) if status.get('valid') is False else [])
        if problems:
            ev.invalid.append(f'Guardrail {gname} is invalid: {"; ".join(problems)}')
            continue
        ev.applied.append(gname)

        ignored: set[str] = set()
        for exc in gspec.get('exceptions') or []:
            m = exc.get('match') or {}
            if re.fullmatch(m.get('name', ''), xr_name) and (not m.get('namespaces') or namespace in m['namespaces']):
                ignored.update(exc.get('ignore') or [])
                ev.exceptions.append(f'{gname}/{exc.get("name", "<unnamed>")}')

        for path, value in flatten(gspec.get('locked')).items():
            if _covered(path, ignored):
                as_defaults.setdefault(path, value)
                continue
            if path in locks and locks[path][0] != value:
                ev.conflicts.append(f'{path} is locked to {locks[path][0]!r} by Guardrail {locks[path][1]} '
                                    f'and to {value!r} by Guardrail {gname}')
            locks.setdefault(path, (value, gname))
        for path, values in (gspec.get('forbidden') or {}).items():
            if not _covered(path, ignored):
                forbidden.append((path, values, gname))
        for path, value in flatten(gspec.get('defaults')).items():
            as_defaults.setdefault(path, value)

        dp = gspec.get('deletionPolicy') or {}
        if 'deletionPolicy' not in ignored and dp.get('allowed'):
            dp_allowed.append((set(dp['allowed']), gname))
        if dp.get('default'):
            if dp_default and dp_default[0] != dp['default']:
                ev.conflicts.append(f'deletionPolicy default is {dp_default[0]!r} in Guardrail {dp_default[1]} '
                                    f'and {dp["default"]!r} in Guardrail {gname}')
            dp_default = dp_default or (dp['default'], gname)

    for path, (value, gname) in locks.items():
        current = get_path(spec, path)
        if current is not _MISSING and current != value:
            ev.violations.append(f'spec.{path} is locked to {value!r} by Guardrail {gname} (got {current!r})')
    for path, values, gname in forbidden:
        current = get_path(spec, path)
        if current is not _MISSING and current in values:
            ev.violations.append(f'spec.{path} value {current!r} is forbidden by Guardrail {gname}')

    ev.deletion_policy = spec.get('deletionPolicy') or (dp_default[0] if dp_default else DEFAULT_DELETION)
    for allowed, gname in dp_allowed:
        if ev.deletion_policy not in allowed:
            ev.violations.append(f'spec.deletionPolicy {ev.deletion_policy!r} is not allowed by Guardrail {gname} '
                                 f'(allowed: {", ".join(sorted(allowed))})')

    for path, value in as_defaults.items():
        if get_path(ev.effective, path) is _MISSING:
            set_path(ev.effective, path, value)
    for path, (value, _) in locks.items():
        set_path(ev.effective, path, value)
    ev.effective['deletionPolicy'] = ev.deletion_policy
    return ev
