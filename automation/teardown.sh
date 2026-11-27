#!/usr/bin/env bash
# =============================================================================
# SMILE4KMU Teardown — stops and removes all Docker test containers + network.
# Only relevant when provision_mode: docker.
# Usage: ./teardown.sh
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG="$SCRIPT_DIR/config.yaml"   # overridden by --config

# Allow --config <file> to select which deployment to tear down
prev=""
for arg in "$@"; do
  if [[ "$prev" == "--config" ]]; then
    [[ "$arg" = /* ]] && CONFIG="$arg" || CONFIG="$SCRIPT_DIR/$arg"
  fi
  prev="$arg"
done

# Extract container names from config.yaml
CONTAINERS=$(python3 - <<EOF
import yaml, sys
with open("$CONFIG") as f:
    cfg = yaml.safe_load(f)
if cfg.get("provision_mode") != "docker":
    print("")
    sys.exit(0)
names = [cfg["server"].get("docker", {}).get("container_name", "smile-server")]
for c in cfg.get("clients", []):
    names.append(c.get("docker", {}).get("container_name", c["name"]))
print(" ".join(names))
EOF
)

if [[ -z "$CONTAINERS" ]]; then
    echo "provision_mode is not 'docker' — nothing to tear down."
    exit 0
fi

# Stop the processes inside each container cleanly before stopping it.
# 'docker stop' only signals PID 1 (sshd); uvicorn and CodeMeterLin are started
# over SSH, so they would otherwise die by SIGKILL when the container ends and
# their Wibu/CodeMeter licenses stay allocated until the lingering time is over.
# Order: apps first (SIGINT: Python runs its cleanup, uvicorn shuts down), then
# CodeMeterLin (SIGTERM), which returns the licenses. Processes that are not
# running are skipped silently, e.g. CodeMeterLin when the optional
# wibu_protector role did not run. /proc is used because the
# slim images ship without ps/pgrep/pkill.
GRACEFUL_STOP='
pids() { for d in /proc/[0-9]*; do c=$(cat "$d/comm" 2>/dev/null) || continue
  case "$c" in $1) echo "${d#/proc/}";; esac; done; }
try_signal() { p=$(pids "$1"); [ -z "$p" ] && return 0
  kill -"$2" $p 2>/dev/null
  i=0; while [ -n "$(pids "$1")" ] && [ $i -lt "$3" ]; do sleep 1; i=$((i+1)); done
  [ -z "$(pids "$1")" ] && echo "    $1: exited after SIG$2 (${i}s)"; }
# stop_wait <comm pattern> <signal> <fallback signal> <timeout s per signal>.
# The fallback matters for processes started in the background, which inherit
# "SIGINT ignored" (Python then installs no KeyboardInterrupt handler).
stop_wait() { [ -z "$(pids "$1")" ] && return 0
  try_signal "$1" "$2" "$4" || try_signal "$1" "$3" "$4" \
    || echo "    $1: STILL RUNNING after SIG$2 and SIG$3"; }
stop_wait uvicorn INT TERM 25
stop_wait "python*" INT TERM 15
stop_wait CodeMeterLin TERM INT 20
true
'
echo "Stopping processes inside containers: $CONTAINERS"
for c in $CONTAINERS; do
  if [[ "$(docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null)" == "true" ]]; then
    echo "  $c:"
    docker exec "$c" sh -c "$GRACEFUL_STOP" || echo "    (could not stop processes in $c)"
  fi
done

echo "Stopping containers: $CONTAINERS"
docker stop -t 30 $CONTAINERS 2>/dev/null && echo "  Containers stopped." || echo "  (some containers were already stopped/gone)"

echo "Removing containers: $CONTAINERS"
docker rm -f $CONTAINERS 2>/dev/null && echo "  Containers removed." || echo "  (some containers were already gone)"

echo "Removing network: smile-net"
docker network rm smile-net 2>/dev/null && echo "  Network removed." || echo "  (network was already gone)"

echo "Done."
