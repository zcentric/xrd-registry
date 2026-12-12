# Connection Secret for Bucket and Cache — short design

Status: approved 2026-12-12 (auth: option 1, copy).

**Why.** Apps need name, region, endpoint and auth to use a bucket or cache, in one place they can
`envFrom`, without knowing which cloud they run on.

**Approaches considered** (for the auth token): (1) copy the token into the connection Secret, so
the app reads one Secret with a ready `CACHE_URL`; (2) reference the token's Secret, so nothing is
copied but every chart wires a second Secret. Picked (1): one Secret is the point; both Secrets
live in the same namespace with the same readers.

**Design.**
- Crossplane v2 has no XR connection secrets; the composition composes a `Secret`
  (function-pythonic `connectionSecret`/`connection`). Name `<metadata.name>-connection`,
  override `spec.writeConnectionSecretToRef.name`.
- Keys `<KIND>_<THING>`, same on every cloud. Bucket: `BUCKET_NAME/REGION/ARN/URL/ENDPOINT`, no
  credentials (apps use their own role). Cache: `CACHE_HOST/PORT/READER_HOST/READER_PORT/ENGINE/
  REGION/TLS/AUTH_TOKEN/CA_CERT/URL`.
- Written once the endpoint exists (pods wait, never start half-configured); a key the provider
  briefly stops reporting keeps its last value; kept as-is while a dependency is missing.
- AWS token: Crossplane reads the Secret `aws.authTokenSecretRef` names (required resource). GCP
  Redis: the MR writes its connection details (AUTH string, server CA) to an internal Secret; the
  function reads them from the observed connection details.
- Never in status.

**Left to the builder.** Key order, URL encoding of the token (percent-encoded).
