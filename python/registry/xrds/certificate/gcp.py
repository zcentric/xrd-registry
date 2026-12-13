"""GCP rendering for Certificate: a Certificate Manager managed certificate, a DNS authorization per distinct domain
and its CNAME record in Cloud DNS (no official module: modelled on the provider resources, the way the AWS module
pairs ACM with Route53; see reference.yaml).

c.cloud_spec already has Guardrail defaults/locks and the root fields applied. managementPolicies and
providerConfigRef are applied by RegistryComposite afterwards.
"""
import hashlib

from registry.core.base import plain
from registry.xrds.topic.gcp import _clean

from .aws import strip

CM = 'certificatemanager.gcp.m.upbound.io/v1beta1'
DNS = 'dns.gcp.m.upbound.io/v1beta1'

# Defaults of the modelled fields (Google's own where it has one). Never in the schema.
DEFAULTS = {'location': 'global', 'createDnsAuthorizations': True, 'createDnsRecords': True, 'dnsTtl': 60, 'zones': {}}
STATES = {'PROVISIONING': 'PENDING_VALIDATION', 'ACTIVE': 'ISSUED'}


def auth_name(name: str, domain: str) -> str:
    """One DNS authorization per domain, named after the XR and the domain (stable when the domain list is reordered)."""
    return f'{name[:56].rstrip("-")}-{hashlib.sha1(domain.encode()).hexdigest()[:6]}'


def compose(c):
    s = {**DEFAULTS, **{k: v for k, v in c.cloud_spec.items() if v is not None}}
    name, loc, project = c.effective['name'], s['location'], c.setting('gcpProject')
    distinct = list(dict.fromkeys(strip(d) for d in s['domains']))
    private = bool(s.get('issuanceConfig'))
    by_dns = s.get('validationMethod') == 'DNS' and not private
    if not by_dns and not private and any(d.startswith('*.') for d in s['domains']):
        raise ValueError('spec.validationMethod: wildcard domains need DNS validation on GCP '
                         '(load balancer authorization cannot prove a wildcard)')
    authorize = by_dns and s['createDnsAuthorizations']
    zone = s.get('managedZone')
    if authorize and s['createDnsRecords'] and (missing := [d for d in distinct if not s['zones'].get(d, zone)]):
        raise ValueError(f'spec.dnsZone (gcp.managedZone) or gcp.zones: no Cloud DNS zone for the authorization record of '
                         f'{", ".join(missing)} (or set gcp.createDnsRecords: false and create the records yourself)')

    def mr(key, kind, for_provider, external=None, api=CM):
        r = c.resources[key](kind, api)
        r.spec.forProvider = _clean({'project': project, **for_provider})
        if external:
            r.metadata.annotations['crossplane.io/external-name'] = external
        return r

    last = c.observed_status.get('gcp') or {}
    known = {a['domain']: a for a in last.get('dnsAuthorizations') or []}
    auths, recs = [], []
    for d in distinct if authorize else []:
        a = mr(f'dns-authorization-{d}', 'DnsAuthorization',
               {'location': loc, 'domain': d, 'type': s.get('dnsAuthorizationType'), 'labels': c.tags}, auth_name(name, d))
        o = plain(a.observed.status.atProvider) or {}
        rec = (o.get('dnsResourceRecord') or [None])[0] or known.get(d, {}).get('record')
        auths.append({'domain': d, 'id': o.get('id') or known.get(d, {}).get('id'), 'record': rec})
        if rec:
            recs.append({'domain': d, 'name': rec['name'], 'type': rec['type'], 'value': rec['data']})
            if s['createDnsRecords']:
                mr(f'validation-{d}', 'RecordSet', {'managedZone': s['zones'].get(d, zone), 'name': rec['name'],
                                                    'type': rec['type'], 'ttl': s['dnsTtl'], 'rrdatas': [rec['data']]},
                   api=DNS)

    # managed.dnsAuthorizations can't change later: the certificate waits for every authorization's id.
    cert_obs, ids = {}, [a['id'] for a in auths]
    if all(ids):
        cert = mr('certificate', 'Certificate', {
            'location': loc, 'description': s.get('description'), 'scope': s.get('scope'), 'labels': c.tags,
            'managed': {'domains': s['domains'], 'issuanceConfig': s.get('issuanceConfig'),
                        'dnsAuthorizations': [*ids, *(s.get('dnsAuthorizations') or [])] or None}}, name)
        cert_obs = plain(cert.observed.status.atProvider) or {}
    managed = cert_obs.get('managed') or {}
    cid = cert_obs.get('id') or last.get('id')
    state = managed.get('state') or last.get('state')
    outputs = {'id': cid, 'state': state, 'sanDnsnames': cert_obs.get('sanDnsnames'),
               'authorizationAttemptInfo': managed.get('authorizationAttemptInfo'),
               'provisioningIssue': managed.get('provisioningIssue'), 'dnsAuthorizations': auths or None}
    for k, v in outputs.items():
        if v:
            c.status.gcp[k] = v
    if cid:
        c.status.certificateId = cid
    if state:
        c.status.certificateStatus = STATES.get(state, state)
    if recs:
        c.status.validationRecords = recs

    # the app-facing connection Secret: the certificate to put in a certificate map / load balancer. No private key.
    c.publish_connection({'CERTIFICATE_ID': cid, 'CERTIFICATE_DOMAIN': s['domains'][0], 'CERTIFICATE_LOCATION': loc},
                         required=('CERTIFICATE_ID',))
