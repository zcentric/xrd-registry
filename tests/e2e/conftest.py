"""e2e helpers. Only OrbStack's local cluster (context `orbstack`) is used; see AGENTS.md."""
import contextlib
import json
import re
import socket
import subprocess
import time

import boto3
import pytest
import urllib3
from botocore.config import Config

K = ['kubectl', '--context', 'orbstack']


def kubectl(*args, input=None, check=True):
    return subprocess.run(K + list(args), input=input, text=True, capture_output=True, check=check).stdout


def apply(obj):
    kubectl('apply', '-f', '-', input=json.dumps(obj))


def get(kind, name, ns=None):
    out = subprocess.run(K + ['get', kind, name, '-o', 'json'] + (['-n', ns] if ns else []),
                         text=True, capture_output=True)
    return json.loads(out.stdout) if out.returncode == 0 else None


def secret_data(name, ns, timeout=120):
    """A Secret's data, decoded, once it exists."""
    import base64
    obj = wait_for(lambda: get('secret', name, ns), timeout=timeout, what=f'Secret {ns}/{name}')
    return {k: base64.b64decode(v).decode() for k, v in (obj.get('data') or {}).items()}


def condition(obj, ctype):
    return next((c for c in (obj or {}).get('status', {}).get('conditions', []) if c['type'] == ctype), {})


def wait_for(fn, timeout=240, every=3, what='condition'):
    end = time.time() + timeout
    while time.time() < end:
        if (v := fn()):
            return v
        time.sleep(every)
    raise AssertionError(f'timed out waiting for {what}')


@pytest.fixture
def namespace(request):
    """A throwaway namespace per test, deleted afterwards (with its XRs)."""
    name = 'e2e-' + re.sub('[^a-z0-9]+', '-', request.node.name.lower())[:40].strip('-')
    apply({'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': name}})
    yield name
    for kind in ('bucket', 'cache', 'queue', 'topic', 'database', 'registry', 'certificate', 'nosqltable', 'fileshare', 'dnsrecord', 'zonelookup', 'networklookup', 'keylookup'):
        kubectl('delete', f'{kind}.platform.zcentric.com', '--all', '-n', name, '--wait', '--timeout=3m', check=False)
    kubectl('delete', 'namespace', name, '--wait=false', check=False)


@pytest.fixture(scope='session')
def aws():
    """aws(service) -> boto3 client to aws-emulator through one port-forward (emulator does no auth)."""
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    pf = subprocess.Popen(K + ['-n', 'aws-emulator', 'port-forward', 'svc/aws-emulator', f'{port}:9297'],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_for(lambda: _open(port), timeout=30, every=0.5, what='port-forward')
        urllib3.disable_warnings()
        yield lambda service: boto3.client(
            service, endpoint_url=f'https://127.0.0.1:{port}', region_name='us-east-1', verify=False,
            aws_access_key_id='test', aws_secret_access_key='test', config=Config(s3={'addressing_style': 'path'}))
    finally:
        pf.terminate()


@pytest.fixture(scope='session')
def s3(aws):
    return aws('s3')


def _open(port):
    with contextlib.suppress(OSError), socket.create_connection(('127.0.0.1', port), timeout=1):
        return True
    return False
