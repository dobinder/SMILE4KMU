#!/bin/bash

# Clean test database before start
TEST_DB="$(pwd)/data/test.db"
if [ -f "$TEST_DB" ]; then
    echo "Removing old test database..."
    rm "$TEST_DB"
    rm "${TEST_DB}-journal" 2>/dev/null || true
fi

export DATABASE_URL="sqlite:///$TEST_DB"
export CA_CERT_PATH="crypto_setup/certs/ca.pem"
export SMILE_IDENTITY="localhost"   # name of the server certificate (used by key-based model protectors)
# TLS 1.3 only, BSI cipher suites / hybrid ML-KEM groups (needs OpenSSL >= 3.5)
export OPENSSL_CONF="$(pwd)/crypto_setup/openssl-smile.cnf"
export LOGLEVEL="DEBUG"

echo "Starting with clean TEST database at $TEST_DB"

uvicorn service.main:app --reload \
    --host 127.0.0.1 --port 8000 \
    --ssl-keyfile=crypto_setup/certs/localhost.key \
    --ssl-certfile=crypto_setup/certs/localhost.pem \
    --ssl-ca-certs=crypto_setup/certs/ca.pem \
    --ssl-cert-reqs 2