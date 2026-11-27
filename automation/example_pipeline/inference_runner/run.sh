#!/usr/bin/env bash
set -euo pipefail

ENV_FILE="/opt/smile/.env"

if [[ ! -f "$ENV_FILE" ]]; then
    echo "ERROR: $ENV_FILE not found. Was Ansible deployment run?" >&2
    exit 1
fi

set -a
source "$ENV_FILE"
set +a

source "$VENV_ACTIVATE"

echo "--- inference_runner startup ---"
python /opt/smile/app/app.py
