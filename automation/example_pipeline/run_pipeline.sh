#!/usr/bin/env bash
# =============================================================================
# SMILE4KMU Example Pipeline Runner
#
# Runs the three pipeline steps in order on the deployed machines via Ansible.
# Each step must complete before the next one starts (sequential by design —
# training needs data, inference needs the model).
#
# Prerequisites:
#   - ./setup.sh --all has been run (containers up + code deployed)
#   - The example_pipeline app_dir entries are set in config.yaml
#
# Usage:
#   cd automation
#   ./example_pipeline/run_pipeline.sh
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AUTOMATION_DIR="$(dirname "$SCRIPT_DIR")"
INVENTORY="$AUTOMATION_DIR/ansible/inventory.yml"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; NC='\033[0m'
info()    { echo -e "${GREEN}[pipeline]${NC} $*"; }
step()    { echo -e "\n${CYAN}======================================${NC}"; echo -e "${CYAN} $*${NC}"; echo -e "${CYAN}======================================${NC}"; }
error()   { echo -e "${RED}[pipeline] ERROR:${NC} $*" >&2; exit 1; }

[[ -f "$INVENTORY" ]] || error "inventory.yml not found. Run ./setup.sh --prepare first."

run_on() {
    local host="$1"
    local label="$2"
    step "Step: $label  (host: $host)"
    ansible "$host" \
        -i "$INVENTORY" \
        -m ansible.builtin.shell \
        -a "bash /opt/smile/app/run.sh"
    info "$label completed"
}

info "Starting example pipeline..."
info "This will verify that all machines can reach the server via mTLS HTTPS."

run_on data_writer_1    "1/3  Data Collection  (data_writer_1 → server)"
run_on model_trainer_1  "2/3  Model Training   (model_trainer_1 → server)"
run_on inference_runner_1 "3/3  Inference       (inference_runner_1 → server)"

echo ""
info "Pipeline complete — all machines communicated with the server successfully."
