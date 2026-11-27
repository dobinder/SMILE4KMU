#!/usr/bin/env bash
# =============================================================================
# SMILE4KMU Setup Script
# Usage: ./setup.sh [--provision] [--prepare] [--deploy] [--all]
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
CONFIG="$SCRIPT_DIR/config.yaml"   # overridden by --config
ANSIBLE_DIR="$SCRIPT_DIR/ansible"

# --- Colours -----------------------------------------------------------------
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'
info()    { echo -e "${GREEN}[smile]${NC} $*"; }
warn()    { echo -e "${YELLOW}[smile]${NC} $*"; }
error()   { echo -e "${RED}[smile]${NC} $*" >&2; exit 1; }

usage() {
  cat <<EOF
Usage: ./setup.sh [OPTIONS]

Options:
  --provision         Start Docker containers (docker provision_mode only)
  --prepare           Regenerate certs and Ansible inventory from config
  --deploy            Run Ansible playbook against all machines
  --all               Run all three steps in order (default when no flag given)
  --config <file>     Config file to use (default: config.yaml).
                      Paths inside the config are relative to automation/.
                      Examples: config.yaml  configs/demo_pipeline.yaml
  -h, --help          Show this help

Examples:
  ./setup.sh --all                                   # Full fresh setup (example pipeline)
  ./setup.sh --config configs/demo_pipeline.yaml --all   # Deploy demo pipeline
  ./setup.sh --prepare --deploy                      # Re-deploy, skip restarting containers
  ./setup.sh --deploy                                # Just re-run Ansible
EOF
}

# --- Parse flags -------------------------------------------------------------
DO_PROVISION=false
DO_PREPARE=false
DO_DEPLOY=false

if [[ $# -eq 0 ]]; then
  DO_PROVISION=true; DO_PREPARE=true; DO_DEPLOY=true
fi

while [[ $# -gt 0 ]]; do
  case "$1" in
    --provision) DO_PROVISION=true ;;
    --prepare)   DO_PREPARE=true ;;
    --deploy)    DO_DEPLOY=true ;;
    --all)       DO_PROVISION=true; DO_PREPARE=true; DO_DEPLOY=true ;;
    --config)
      shift
      [[ $# -eq 0 ]] && error "--config requires a file argument."
      # Resolve relative to SCRIPT_DIR so callers don't need to worry about cwd
      [[ "$1" = /* ]] && CONFIG="$1" || CONFIG="$SCRIPT_DIR/$1"
      [[ -f "$CONFIG" ]] || error "Config file not found: $CONFIG"
      ;;
    -h|--help)   usage; exit 0 ;;
    *) error "Unknown option: $1. Run ./setup.sh --help for usage." ;;
  esac
  shift
done

# --- Prerequisite checks -----------------------------------------------------
info "Checking prerequisites..."

command -v python3 >/dev/null 2>&1 || error "python3 is required but not found."
python3 -c "import yaml" 2>/dev/null  || error "PyYAML is required: pip install pyyaml"
if $DO_PREPARE; then
  # crypto_setup/generate_certs.py creates hybrid (ECDSA + ML-DSA) identities.
  python3 -c "import cryptography, oqs" 2>/dev/null \
    || error "cryptography and liboqs-python are required for --prepare: pip install cryptography liboqs-python==0.16.0.1 (liboqs is built on first import; needs git, cmake, a C compiler and OpenSSL headers)."
fi

if $DO_PROVISION; then
  command -v docker >/dev/null 2>&1 || error "docker is required for --provision."
fi

if $DO_DEPLOY; then
  command -v ansible-playbook >/dev/null 2>&1 || error "ansible is required for --deploy. Install with: pip install ansible"
  command -v rsync >/dev/null 2>&1 || warn "rsync not found — repo sync will fall back to the copy module (slower)."
fi

echo ""
info "=== SMILE4KMU Setup ==="

# --- Step 1: Provision -------------------------------------------------------
if $DO_PROVISION; then
  echo ""
  info "--- Step 1: Provisioning machines ---"
  python3 "$SCRIPT_DIR/scripts/provision.py" "$CONFIG" "$SCRIPT_DIR"
  info "Waiting 5 s for SSH to become available..."
  sleep 5
fi

# --- Step 2: Prepare (certs + inventory) -------------------------------------
if $DO_PREPARE; then
  echo ""
  info "--- Step 2: Generating certs and Ansible inventory ---"
  info "Using config: $CONFIG"
  # Pass SCRIPT_DIR as base_dir so relative paths in config always resolve
  # from automation/, regardless of where the config file itself lives.
  python3 "$SCRIPT_DIR/scripts/prepare.py" "$CONFIG" "$REPO_ROOT" "$ANSIBLE_DIR" "$SCRIPT_DIR"
fi

# --- Step 3: Deploy via Ansible ----------------------------------------------
if $DO_DEPLOY; then
  echo ""
  info "--- Step 3: Deploying via Ansible ---"

  # Install required Ansible collections (idempotent)
  ansible-galaxy collection install -r "$ANSIBLE_DIR/requirements.yml" --ignore-errors

  cd "$SCRIPT_DIR"
  ansible-playbook \
    -i "$ANSIBLE_DIR/inventory.yml" \
    "$ANSIBLE_DIR/site.yml" \
    -v
fi

echo ""
info "=== Setup complete ==="
