from registry.core.guardrails import evaluate, validate


def g(name, **spec):
    spec.setdefault('target', {'kind': 'Bucket'})
    return {'metadata': {'name': name}, 'spec': spec}


BASE = g('baseline',
         locked={'aws': {'blockPublicAcls': True, 'objectOwnership': 'BucketOwnerEnforced'}},
         defaults={'aws': {'versioning': {'enabled': 'true'}}},
         forbidden={'aws.acl': ['public-read', 'public-read-write']},
         deletionPolicy={'allowed': ['Retain', 'Delete'], 'default': 'Retain'})


def ev(spec, guardrails=(BASE,), name='x', namespace='team-a', ns_labels=None):
    spec = {'name': 'team-a-assets', 'provider': 'aws', 'aws': {'region': 'us-east-1'}, **spec}
    return evaluate(spec, name, namespace, ns_labels or {}, 'Bucket', list(guardrails))


def test_lock_filled_when_unset():
    e = ev({})
    assert not e.violations
    assert e.effective['aws']['blockPublicAcls'] is True
    assert e.effective['aws']['objectOwnership'] == 'BucketOwnerEnforced'
    assert e.applied == ['baseline']


def test_lock_same_value_ok():
    assert not ev({'aws': {'region': 'us-east-1', 'blockPublicAcls': True}}).violations


def test_lock_different_value_rejected():
    e = ev({'aws': {'region': 'us-east-1', 'blockPublicAcls': False}})
    assert len(e.violations) == 1
    assert 'aws.blockPublicAcls' in e.violations[0] and 'baseline' in e.violations[0]


def test_forbidden_value_rejected():
    e = ev({'aws': {'region': 'us-east-1', 'acl': 'public-read'}})
    assert any('aws.acl' in v for v in e.violations)
    assert not ev({'aws': {'region': 'us-east-1', 'acl': 'private'}}).violations


def test_defaults_only_when_unset():
    assert ev({}).effective['aws']['versioning'] == {'enabled': 'true'}
    e = ev({'aws': {'region': 'us-east-1', 'versioning': {'enabled': 'false'}}})
    assert e.effective['aws']['versioning'] == {'enabled': 'false'}


def test_deletion_policy_default_and_allowed():
    assert ev({}).deletion_policy == 'Retain'
    assert ev({}, guardrails=[]).deletion_policy == 'Retain'
    assert ev({}, guardrails=[g('d', deletionPolicy={'default': 'Delete'})]).deletion_policy == 'Delete'
    e = ev({'deletionPolicy': 'Force'})
    assert any('deletionPolicy' in v for v in e.violations)


def test_namespace_selector():
    sel = g('prod-only', namespaceSelector={'matchLabels': {'env': 'prod'}}, locked={'aws': {'region': 'eu-west-1'}})
    assert ev({}, guardrails=[sel], ns_labels={'env': 'dev'}).applied == []
    assert ev({}, guardrails=[sel], ns_labels={'env': 'prod'}).violations


def test_other_target_kind_ignored():
    other = g('db', target={'kind': 'Database'}, locked={'aws': {'region': 'eu-west-1'}})
    assert ev({}, guardrails=[other]).applied == []


EXC = g('baseline-exc',
        locked={'aws': {'blockPublicAcls': True}},
        forbidden={'aws.acl': ['public-read']},
        exceptions=[{'name': 'website', 'match': {'name': '^company-.*-site$'},
                     'ignore': ['aws.blockPublicAcls', 'aws.acl'], 'reason': 'SEC-1'}])


def test_exception_regex_fullmatch():
    spec = {'name': 'company-web-site', 'aws': {'region': 'us-east-1', 'blockPublicAcls': False, 'acl': 'public-read'}}
    e = ev(spec, guardrails=[EXC])
    assert not e.violations and e.exceptions == ['baseline-exc/website']
    # partial match must not exempt
    spec['name'] = 'company-web-site-2'
    assert len(ev(spec, guardrails=[EXC]).violations) == 2


def test_exception_turns_lock_into_default():
    e = ev({'name': 'company-web-site'}, guardrails=[EXC])
    assert e.effective['aws']['blockPublicAcls'] is True


def test_exception_namespace_filter():
    exc = g('n', locked={'aws': {'blockPublicAcls': True}},
            exceptions=[{'name': 'w', 'match': {'name': '.*', 'namespaces': ['web']}, 'ignore': ['aws.blockPublicAcls']}])
    spec = {'aws': {'region': 'us-east-1', 'blockPublicAcls': False}}
    assert ev(spec, guardrails=[exc], namespace='web').violations == []
    assert ev(spec, guardrails=[exc], namespace='other').violations


def test_conflicting_locks():
    a = g('a', locked={'aws': {'region': 'us-east-1'}})
    b = g('b', locked={'aws': {'region': 'eu-west-1'}})
    e = ev({}, guardrails=[a, b])
    assert e.conflicts and 'aws.region' in e.conflicts[0]


def test_invalid_guardrail_fails_closed():
    bad = g('bad', exceptions=[{'name': 'x', 'match': {'name': '(['}, 'ignore': ['aws.nope']}])
    e = ev({}, guardrails=[bad])
    assert e.invalid and 'bad' in e.invalid[0]


def test_guardrail_marked_invalid_in_status_fails_closed():
    bad = {**BASE, 'status': {'valid': False, 'problems': ['unknown path aws.foo']}}
    assert ev({}, guardrails=[bad]).invalid


def test_validate_against_schema():
    schema = {'properties': {'aws': {'properties': {'blockPublicAcls': {}, 'objectOwnership': {},
                                                   'versioning': {'properties': {'enabled': {}}}, 'acl': {}}}}}
    assert validate(BASE, schema) == []
    bad = g('b', locked={'aws': {'nope': 1}}, forbidden={'aws.zzz': ['x']})
    problems = validate(bad, schema)
    assert any('aws.nope' in p for p in problems) and any('aws.zzz' in p for p in problems)
    assert validate(BASE, None) == ['target kind Bucket: no such XRD in the registry']
