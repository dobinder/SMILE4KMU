#!/usr/bin/env python3
from __future__ import annotations
"""
Provision phase: starts Docker test containers from automation/config.yaml.
Only runs when provision_mode == "docker". For real machines (provision_mode: ssh)
this script exits immediately — Ansible connects directly.

Each machine in config.yaml gets one container that:
  - Runs sshd so Ansible can connect to it
  - Is attached to a shared Docker network so containers resolve each other by name
  - Exposes its SSH port to a unique host port for Ansible

Run via setup.sh --provision, or directly:
  python3 scripts/provision.py <config_path> <automation_dir>
"""

import subprocess
import sys
from pathlib import Path

import yaml


NETWORK_NAME = "smile-net"


def run(cmd: list, check: bool = True) -> subprocess.CompletedProcess:
    print(f"  $ {' '.join(str(c) for c in cmd)}")
    return subprocess.run(cmd, check=check)


def container_running(name: str) -> bool:
    result = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Running}}", name],
        capture_output=True,
        text=True,
    )
    return result.returncode == 0 and result.stdout.strip() == "true"


def ensure_network() -> None:
    result = subprocess.run(
        ["docker", "network", "inspect", NETWORK_NAME],
        capture_output=True,
    )
    if result.returncode != 0:
        print(f"  Creating Docker network '{NETWORK_NAME}'...")
        run(["docker", "network", "create", NETWORK_NAME])
    else:
        print(f"  Docker network '{NETWORK_NAME}' already exists.")


def build_image(image_tag: str, automation_dir: Path, dockerfile: str = "Dockerfile") -> None:
    dockerfile_path = automation_dir / dockerfile
    if not dockerfile_path.exists():
        print(f"ERROR: Dockerfile not found: {dockerfile_path}", file=sys.stderr)
        sys.exit(1)
    print(f"  Building image '{image_tag}' from {dockerfile_path} ...")
    run(["docker", "build", "-t", image_tag, "-f", str(dockerfile_path), str(automation_dir)])


def start_container(
    name: str,
    hostname: str,
    ssh_port: int,
    image_tag: str,
    extra_ports: list[str] | None = None,
) -> None:
    if container_running(name):
        print(f"  Container '{name}' already running — skipping.")
        return

    # Remove any stopped container with this name
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)

    port_bindings = ["-p", f"127.0.0.1:{ssh_port}:22"]
    for ep in (extra_ports or []):
        port_bindings += ["-p", f"127.0.0.1:{ep}"]

    print(f"  Starting container '{name}' (SSH :{ssh_port}" +
          (f", extra ports: {', '.join(extra_ports)}" if extra_ports else "") + ") ...")
    run([
        "docker", "run", "-d",
        "--name", name,
        "--hostname", hostname,
        "--network", NETWORK_NAME,
        *port_bindings,
        image_tag,
    ])


def main(config_path: Path, automation_dir: Path) -> None:
    with open(config_path) as f:
        cfg = yaml.safe_load(f)

    if cfg.get("provision_mode") != "docker":
        print("provision_mode is not 'docker' — skipping container provisioning.")
        return

    server = cfg["server"]
    clients = cfg.get("clients", [])

    def _machine(node: dict, default_name: str, hostname: str) -> dict:
        d = node.get("docker", {})
        return {
            "name":        d.get("container_name", default_name),
            "hostname":    hostname,
            "ssh_port":    node["ssh_port"],
            "image_tag":   d.get("image_tag", "smile-node"),
            "dockerfile":  d.get("dockerfile", "Dockerfile"),
            "extra_ports": d.get("extra_ports", []),
        }

    # Collect all machines: server first, then clients
    machines = [_machine(server, "smile-server", server["host"])] + [
        _machine(c, c["name"], c["name"]) for c in clients
    ]

    # Build all unique images (keyed by tag+dockerfile so different bases coexist)
    built: set[tuple[str, str]] = set()
    for m in machines:
        key = (m["image_tag"], m["dockerfile"])
        if key not in built:
            build_image(m["image_tag"], automation_dir, m["dockerfile"])
            built.add(key)

    ensure_network()

    for m in machines:
        start_container(m["name"], m["hostname"], m["ssh_port"], m["image_tag"], m["extra_ports"])

    print("")
    print("All containers started. To stop and remove them:")
    names = " ".join(m["name"] for m in machines)
    print(f"  docker rm -f {names}")
    print(f"  docker network rm {NETWORK_NAME}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <config_path> <automation_dir>")
        sys.exit(1)
    main(Path(sys.argv[1]), Path(sys.argv[2]))
