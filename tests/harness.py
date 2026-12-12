"""Runs a registry composite exactly as Crossplane would, without a cluster.

Calls function-pythonic's FunctionRunner with a real RunFunctionRequest and answers
required-resource requests from `cluster` the way Crossplane does (name match, or label
match where an empty label set selects everything), looping until requirements settle.
"""
import asyncio
import base64

from crossplane.pythonic.function import FunctionRunner
from crossplane.pythonic.proto.v1 import run_function_pb2 as fnv1
from google.protobuf import json_format


def _matches(sel: dict, obj: dict) -> bool:
    meta = obj.get('metadata', {})
    if sel.get('apiVersion') != obj.get('apiVersion') or sel.get('kind') != obj.get('kind'):
        return False
    if sel.get('namespace', '') != meta.get('namespace', ''):
        return False
    if 'matchName' in sel:
        return meta.get('name') == sel['matchName']
    if 'matchLabels' in sel:
        labels = meta.get('labels', {})
        return all(labels.get(k) == v for k, v in (sel['matchLabels'].get('labels') or {}).items())
    return False


def run(xr: dict, composite: str, observed: dict | None = None, cluster: list | None = None,
        bootstrap: dict | None = None, connections: dict | None = None) -> dict:
    """Returns {'xr': desired composite, 'resources': {name: obj}, 'results': [...], 'requirements': {...},
    'passes': n}. `connections` = {resource name: {key: str}}, the observed resources' connection
    details (what a provider wrote to its connection Secret). `bootstrap` = requirements from an earlier reconcile, answered before the first
    call (Crossplane does this from the second reconcile on)."""
    request = {
        'meta': {'tag': 'test'},
        'input': {'apiVersion': 'pythonic.fn.crossplane.io/v1alpha1', 'kind': 'Composite',
                  'composite': composite, 'step': 'compose'},
        'observed': {'composite': {'resource': xr},
                     'resources': {k: {'resource': v, 'connectionDetails': {
                         ck: base64.b64encode(cv.encode()).decode() for ck, cv in (connections or {}).get(k, {}).items()}}
                         for k, v in (observed or {}).items()}},
    }
    runner = FunctionRunner()
    asked = None
    if bootstrap:
        asked = bootstrap
        request['requiredResources'] = {
            name: {'items': [{'resource': o} for o in (cluster or []) if _matches(sel, o)]}
            for name, sel in bootstrap.items()}
    passes = 0
    for _ in range(5):
        passes += 1
        req = json_format.ParseDict(request, fnv1.RunFunctionRequest())
        resp = json_format.MessageToDict(asyncio.run(runner.RunFunction(req)))
        wanted = (resp.get('requirements') or {}).get('resources') or {}
        # Crossplane stops at a fatal result. A fatal response asks for no requirements, so without this the loop
        # would re-run without them and end on a pass that never got to the failing code, hiding the error.
        if wanted == asked or any(r.get('severity') == 'SEVERITY_FATAL' for r in resp.get('results') or []):
            break
        asked = wanted
        request['requiredResources'] = {
            name: {'items': [{'resource': o} for o in (cluster or []) if _matches(sel, o)]}
            for name, sel in wanted.items()}
        request['context'] = resp.get('context', {})
    desired = resp.get('desired') or {}
    return {
        'xr': (desired.get('composite') or {}).get('resource') or {},
        'resources': {k: v.get('resource') for k, v in (desired.get('resources') or {}).items()},
        'results': resp.get('results') or [],
        'requirements': asked or {},
        'passes': passes,
        'ready': {k: v.get('ready') for k, v in (desired.get('resources') or {}).items()},
        'conditions': resp.get('conditions') or [],
    }


def fatal(out: dict) -> list[str]:
    return [r.get('message', '') for r in out['results'] if r.get('severity') == 'SEVERITY_FATAL']
