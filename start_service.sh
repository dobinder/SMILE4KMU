#!/bin/bash
export DATABASE_URL="sqlite:///$(pwd)/data/ml_data.db"
export CA_CERT_PATH="crypto_setup/certs/ca.pem"
export SMILE_IDENTITY="localhost"   # name of the server certificate (used by key-based model protectors)
# TLS 1.3 only, BSI cipher suites / hybrid ML-KEM groups (needs OpenSSL >= 3.5)
export OPENSSL_CONF="$(pwd)/crypto_setup/openssl-smile.cnf"
export LOGLEVEL="INFO"
# No protector is selected by default, so model protection is off. Several exist
# and none runs without setup; pick one explicitly to turn it on:
#   HybridKemProtector  - also needs SMILE_MODEL_RECIPIENTS, e.g. "localhost,data_writer_1"
#   WibuModelProtection - needs the CodeMeter runtime and licenses
# export SMILE_PROTECTOR="HybridKemProtector"
export SMILE_PROTECTOR_ENABLED="${SMILE_PROTECTOR_ENABLED:-false}"
# export SMILE_ENABLED_MODEL_CHECKS="PickleScanCheck"
# export SMILE_ENABLED_DATA_CHECKS="ExampleOutlierCheck"

# Discard database files if flag is passed
if [[ "${1}" == "--clean-db" ]]; then
    rm -f data/*.db
    shift
fi

uvicorn service.main:app --reload \
    --host 127.0.0.1 --port 8000 \
    --ssl-keyfile=crypto_setup/certs/localhost.key \
    --ssl-certfile=crypto_setup/certs/localhost.pem \
    --ssl-ca-certs=crypto_setup/certs/ca.pem \
    --ssl-cert-reqs 2