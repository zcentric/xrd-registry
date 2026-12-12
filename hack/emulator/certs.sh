#!/usr/bin/env bash
# Local-only TLS for reaching aws-emulator. The emulator's own cert covers only 127.0.0.1/localhost
# and changes on every start, and the AWS SDK prefixes the account id to some hostnames
# (S3 Control: 000000000000.<host>). So each client pod gets a socat sidecar that terminates TLS
# with this stable cert for aws.emulator.local + *.aws.emulator.local, then re-encrypts to the
# emulator. Generated once; kept in the cluster.
source "$(dirname "$0")/../lib.sh"
k create namespace crossplane-system --dry-run=client -o yaml | k apply -f - >/dev/null
if ! k -n crossplane-system get secret aws-emulator-tls >/dev/null 2>&1; then
  D=$(mktemp -d); trap 'rm -rf "$D"' EXIT
  openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=xrd-registry local CA" \
    -keyout "$D/ca.key" -out "$D/ca.pem" 2>/dev/null
  openssl req -newkey rsa:2048 -nodes -subj "/CN=aws.emulator.local" \
    -keyout "$D/tls.key" -out "$D/tls.csr" 2>/dev/null
  printf 'subjectAltName=DNS:aws.emulator.local,DNS:*.aws.emulator.local,IP:127.0.0.1\n' > "$D/ext"
  openssl x509 -req -in "$D/tls.csr" -CA "$D/ca.pem" -CAkey "$D/ca.key" -CAcreateserial \
    -days 3650 -extfile "$D/ext" -out "$D/tls.crt" 2>/dev/null
  cat "$D/tls.crt" "$D/tls.key" > "$D/tls.pem"
  k -n crossplane-system create secret generic aws-emulator-tls \
    --from-file=tls.pem="$D/tls.pem" --from-file=ca.pem="$D/ca.pem" >/dev/null
  log "generated local emulator TLS"
fi
# Any non-empty keys work: the emulator runs with --auth off.
k -n crossplane-system create secret generic aws-emulator-creds \
  --from-literal=credentials=$'[default]\naws_access_key_id = emulator\naws_secret_access_key = emulator\n' \
  --dry-run=client -o yaml | k apply -f - >/dev/null
