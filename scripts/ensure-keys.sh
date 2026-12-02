#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
key=${RAUC_KEY:-keys/dev.key.pem}
cert=${RAUC_CERT:-keys/dev.cert.pem}
if [ ! -f "$key" ] || [ ! -f "$cert" ]; then
    if [ -n "${RAUC_KEY:-}${RAUC_CERT:-}" ]; then
        echo "Both RAUC_KEY and RAUC_CERT must exist" >&2; exit 1
    fi
    umask 077
    openssl req -x509 -newkey rsa:3072 -nodes -sha256 -days 3650 \
        -subj '/CN=Pi Printserver Development Update/' \
        -addext 'keyUsage=critical,digitalSignature,keyCertSign,cRLSign' \
        -addext 'extendedKeyUsage=codeSigning' \
        -addext 'basicConstraints=critical,CA:TRUE' \
        -keyout "$key" -out "$cert"
fi
