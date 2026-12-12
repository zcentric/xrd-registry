import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location('tfschema', Path('hack/tfschema.py'))
tfschema = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tfschema)


def test_camel():
    assert tfschema.camel('attach_deny_insecure_transport_policy') == 'attachDenyInsecureTransportPolicy'


def test_primitives_and_collections():
    assert tfschema.parse_type('map(string)') == {'type': 'object', 'additionalProperties': {'type': 'string'}}
    assert tfschema.parse_type('list(number)') == {'type': 'array', 'items': {'type': 'number'}}


def test_object_optional_default_and_comments():
    src = '''object({
      # a comment
      rule = optional(object({
        bucket_key_enabled = optional(bool)
        apply = optional(list(string), [])
      }))
      target_bucket = string
      from_port = optional(number, 2049) // trailing
    })'''
    node = tfschema.parse_type(src)
    assert node['required'] == ['targetBucket']
    assert node['properties']['rule']['properties']['bucketKeyEnabled'] == {'type': 'boolean'}
    assert node['properties']['fromPort']['description'] == 'Default: 2049.'


def test_empty_object_preserves_unknown():
    assert tfschema.parse_type('object({})')['x-kubernetes-preserve-unknown-fields'] is True
