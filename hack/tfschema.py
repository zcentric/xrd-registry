#!/usr/bin/env python3
"""Terraform module inputs -> XRD OpenAPI schema for one cloud block.

Usage:
  hack/tfschema.py <inputs.json> <reference.yaml> <cloud>             # prints YAML for spec.<cloud>
  hack/tfschema.py <inputs.json> <reference.yaml> <cloud> defaults    # module defaults -> MODULE_DEFAULTS
  inputs.json = `curl .../v1/modules/<ns>/<name>/<provider>/<version> | jq .root.inputs`
  <cloud> may be `gcp:<submodule>` for a cloud modelled as one sub-block per submodule
  (reference.yaml variables carry `submodule:`, fields `<block>.<field>`; "" = root module);
  inputs.json is then `jq '.submodules[] | select(.path == "modules/<submodule>") | .inputs'`.

Only variables marked `supported` in reference.yaml are emitted, under their `field` name.
Nested object keys are camelCased like top-level ones. No `default:` is emitted (defaults
live in Python so Guardrail defaults/locks can tell "unset" from "set"); the module default
is put in the description instead.
"""
import json
import re
import sys

import yaml


def camel(s: str) -> str:
    head, *rest = s.split('_')
    return head + ''.join(p[:1].upper() + p[1:] for p in rest)


_TOKEN = re.compile(r'\s+|#[^\n]*|//[^\n]*|("(?:\\.|[^"\\])*")|([A-Za-z_][A-Za-z0-9_\-]*)|(-?\d+(?:\.\d+)?)|(.)')


def tokenize(src: str) -> list[str]:
    out = []
    for m in _TOKEN.finditer(src):
        tok = m.group(1) or m.group(2) or m.group(3) or m.group(4)
        if tok:
            out.append(tok)
    return out


class Parser:
    def __init__(self, src: str):
        self.toks = tokenize(src)
        self.i = 0

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else None

    def take(self, expect=None):
        tok = self.peek()
        if expect is not None and tok != expect:
            raise ValueError(f'expected {expect!r}, got {tok!r} at {self.i}: {" ".join(self.toks[:self.i + 3])}')
        self.i += 1
        return tok

    def type(self) -> dict:
        name = self.take()
        if name in ('string', 'number', 'bool', 'any'):
            return {'string': {'type': 'string'}, 'number': {'type': 'number'}, 'bool': {'type': 'boolean'},
                    'any': {'x-kubernetes-preserve-unknown-fields': True}}[name]
        self.take('(')
        if name in ('list', 'set'):
            node = {'type': 'array', 'items': self.type()}
        elif name == 'map':
            node = {'type': 'object', 'additionalProperties': self.type()}
        elif name == 'tuple':
            self.take('[')
            items = []
            while self.peek() != ']':
                items.append(self.type())
                if self.peek() == ',':
                    self.take()
            self.take(']')
            node = {'type': 'array', 'items': items[0] if items else {}}
        elif name == 'object':
            self.take('{')
            props, required = {}, []
            while self.peek() != '}':
                key = self.take()
                self.take('=')
                optional = self.peek() == 'optional'
                if optional:
                    self.take()
                    self.take('(')
                    sub = self.type()
                    if self.peek() == ',':
                        self.take()
                        default = self.value()
                        sub = {**sub, 'description': f'Default: {json.dumps(default)}.'}
                    self.take(')')
                else:
                    sub = self.type()
                    required.append(camel(key))
                props[camel(key)] = sub
                if self.peek() == ',':
                    self.take()
            self.take('}')
            node = {'type': 'object', 'properties': props}
            if required:
                node['required'] = required
            if not props:
                node['x-kubernetes-preserve-unknown-fields'] = True
        else:
            raise ValueError(f'unknown type constructor {name!r}')
        self.take(')')
        return node

    def value(self):
        tok = self.take()
        if tok.startswith('"'):
            return json.loads(tok)
        if tok in ('true', 'false'):
            return tok == 'true'
        if tok == 'null':
            return None
        if re.fullmatch(r'-?\d+(\.\d+)?', tok):
            return float(tok) if '.' in tok else int(tok)
        if tok in ('[', '{'):
            close, out = (']', []) if tok == '[' else ('}', {})
            while self.peek() != close:
                if tok == '[':
                    out.append(self.value())
                else:
                    k = self.take().strip('"')
                    self.take('=') if self.peek() == '=' else self.take(':')
                    out[k] = self.value()
                if self.peek() == ',':
                    self.take()
            self.take(close)
            return out
        raise ValueError(f'unexpected value token {tok!r}')


def parse_type(src: str) -> dict:
    p = Parser(src)
    node = p.type()
    if p.peek() is not None:
        raise ValueError(f'trailing tokens in type: {p.toks[p.i:]}')
    return node


def parse_default(raw):
    if raw is None or raw == 'null':
        return None
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return raw


def variables(reference: dict, cloud: str) -> list[dict]:
    """Supported variables of `cloud` (or `cloud:submodule`), fields relative to the sub-block."""
    cloud, _, sub = cloud.partition(':')
    out = []
    for v in reference['clouds'][cloud]['variables']:
        if v['status'] != 'supported' or ('submodule' in v and v['submodule'] != sub):
            continue
        out.append({**v, 'field': v['field'].split('.', 1)[1]} if 'submodule' in v else v)
    return out


def cloud_schema(inputs: list[dict], reference: dict, cloud: str) -> dict:
    by_name = {i['name']: i for i in inputs}
    props = {}
    for v in variables(reference, cloud):
        inp = by_name[v['name']]
        node = parse_type(inp['type'])
        desc = (inp.get('description') or '').strip()
        default = parse_default(inp.get('default'))
        if default not in (None, {}, [], ''):
            desc += f' Module default: {json.dumps(default)}.'
        node = {**node, 'description': f'{desc} (TF: {v["name"]})'.strip()}
        props[v['field']] = node
    return {'type': 'object', 'properties': dict(sorted(props.items()))}


def module_defaults(inputs: list[dict], reference: dict, cloud: str) -> dict:
    """{field: default} for supported variables with a non-null module default (camelCased nested keys)."""
    by_name = {i['name']: i for i in inputs}

    def camel_keys(x):
        if isinstance(x, dict):
            return {camel(k): camel_keys(v) for k, v in x.items()}
        if isinstance(x, list):
            return [camel_keys(i) for i in x]
        return x
    out = {}
    for v in variables(reference, cloud):
        d = parse_default(by_name[v['name']].get('default'))
        if d not in (None, {}, []):
            out[v['field']] = camel_keys(d)
    return out


if __name__ == '__main__':
    inputs = json.load(open(sys.argv[1]))
    ref = yaml.safe_load(open(sys.argv[2]))
    mode = sys.argv[4] if len(sys.argv) > 4 else 'schema'
    data = module_defaults(inputs, ref, sys.argv[3]) if mode == 'defaults' else cloud_schema(inputs, ref, sys.argv[3])
    yaml.safe_dump(data, sys.stdout, sort_keys=False, width=120)
