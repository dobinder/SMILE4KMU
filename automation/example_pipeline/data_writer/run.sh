#!/usr/bin/env bash
# Startup script for the data_writer machine.
# Sources /opt/smile/.env (written by Ansible) then runs the app.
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

echo "--- data_writer startup ---"
python /opt/smile/app/app.py
