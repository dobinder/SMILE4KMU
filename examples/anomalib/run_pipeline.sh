#!/usr/bin/env bash
# =============================================================================
# SMILE4KMU Anomalib Pipeline Runner
#
# Runs the anomalib pipeline steps in order on deployed machines via Ansible.
# Step order is sequential by design.
#
# Prerequisites:
#   - ./automation/setup.sh --config ../examples/anomalib/config.yaml --all has been run
#   - inventory.yml contains hosts from examples/anomalib/config.yaml
#
# Usage:
#   bash ./examples/anomalib/run_pipeline.sh
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
AUTOMATION_DIR="$REPO_ROOT/automation"
INVENTORY="$AUTOMATION_DIR/ansible/inventory.yml"

RED='\033[0;31m'; GREEN='\033[0;32m'; CYAN='\033[0;36m'; NC='\033[0m'
info()    { echo -e "${GREEN}[anomalib-pipeline]${NC} $*"; }
step()    { echo -e "\n${CYAN}======================================${NC}"; echo -e "${CYAN} $*${NC}"; echo -e "${CYAN}======================================${NC}"; }
error()   { echo -e "${RED}[anomalib-pipeline] ERROR:${NC} $*" >&2; exit 1; }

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

info "Starting anomalib pipeline..."
info "This verifies end-to-end mTLS communication and model flow."

run_on camera_client_1 "1/2  Data Collection  (camera_client_1 -> server)"
run_on anomalib_runner_1 "2/2  Train + Inference  (anomalib_runner_1 -> server)"

echo ""
info "Anomalib pipeline complete."
