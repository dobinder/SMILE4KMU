# SMILE4KMU Automation

Automated deployment of the SMILE service and its client machines.
One config file → certs generated → code deployed → machines wired together.

## Prerequisites

On the **control machine** (the machine you run setup from):

```bash
pip install ansible pyyaml cryptography
apt install sshpass  #is used for deploy to target machines
ansible-galaxy collection install ansible.posix   # or let setup.sh do it
```
For Docker-based testing, Docker must also be installed.

### WIBU Protection setup (optional)

Only needed when `protector: WibuModelProtection` is set in [config.yaml](config.yaml).
With any other protector (or `protector_enabled: false`) the `wibu_protector` Ansible
role is skipped and none of the files below are required.

- Target machines must be **Debian/Ubuntu-based** (CodeMeter ships as `.deb` and needs glibc).
  The role stops with an error on other hosts, e.g. Alpine.
- Provide the following Wibu distributions at [shared/model_protector/wb-dist](../shared/model_protector/wb-dist)
  (ensure exact file name beginnings):
  - `codemeter-lite_`
  - `codemeter-lite-dev_`
  - `axprotector_`
  - `axprotector-dev_`
  - *note that codemeter-lite versions > 9 resulted in problems*
- Provide the following cloud container credential files at [shared/model_protector/wb-cred](../shared/model_protector/wb-cred)
  (ensure exact file names):
  - `encryption.wbc`: imported on hosts listed in `wb_protector_cfg.encryption_license_hosts`
  - `model.wbc`: imported on hosts listed in `wb_protector_cfg.model_license_hosts`. Its container
    must hold the model license from `FirmCode`/`ProductCode` in
    [encrypt_model.WibuCpsConf.template](../shared/model_protector/wb-unprotected/encrypt_model.WibuCpsConf.template)
    (currently `6000010:201000`). Every host that decrypts models needs it: the server (it decrypts
    uploads to run the model checks) and every client that runs inference.
    The license must allow that many hosts at the same time.
  - *note that an AxProtector license typically has a lingering time of 30 min after activation
    on a host → reruns of the setup/pipeline within that time will result in errors*
- Troubleshooting: if an upload is quarantined with `no usable license <FirmCode>:<ProductCode> on this host`,
  run `cmu -x` on that host and check that the product code is listed.


## Quick Start (Docker test environment)

```bash
cd automation

# 1. Edit config.yaml — define your machines, roles, and optional app code
#    (The defaults already configure a 3-machine iris pipeline example)

# 2. Run everything
./setup.sh --all

# 3. Verify mTLS is working
./verify_mtls.sh

# 4. Run the example pipeline (proves end-to-end connectivity)
./example_pipeline/run_pipeline.sh

# 5. Tear down when done
./teardown.sh
```

## The One Config File

**`automation/config.yaml`** is the single source of truth. Everything else is generated from it.

```yaml
provision_mode: docker    # "docker" or "ssh"

server:
  host: smile-server      # hostname/IP clients use to reach the server
                          # becomes the TLS cert CN → must be DNS-resolvable or an IP
  port: 8000
  ssh_host: 127.0.0.1     # where Ansible connects for deployment
  ssh_port: 2220
  ssh_user: root
  ssh_password: password
  docker:
    container_name: smile-server
    image_tag: smile-node
    dockerfile: Dockerfile          # optional: custom Dockerfile (default: Dockerfile)
  # app_dir: ../my_server_app/      # optional: extra code to copy to the server
  # startup_script: run.sh          # optional: run after SMILE service starts
  # checks_dir: my_pipeline/server_checks/   # optional: pipeline-specific server checks
  # extra_requirements: my_pipeline/requirements.txt  # optional: extra pip deps

clients:
  - name: data_writer_1             # becomes the TLS client cert CN
    roles:                          # controls what this machine can do
      - write_data
      - manage_datasets
      - read_data
    ssh_host: 127.0.0.1
    ssh_port: 2221
    ssh_user: root
    ssh_password: password
    docker:
      container_name: smile-data-writer
      image_tag: smile-node
      # extra_ports: ["8080:8080"]  # optional: expose additional ports
    app_dir: example_pipeline/data_writer/    # code deployed to /opt/smile/app/
    # startup_script: run.sh                  # auto-run on deploy
    # checks_dir: my_pipeline/client_checks/  # optional: pipeline-specific client checks
    # extra_requirements: my_pipeline/requirements.txt  # optional: extra pip deps
```

Available roles: `write_data`, `manage_datasets`, `read_data`, `write_model`, `read_model`, `manage_quarantine`

All paths in the config are resolved relative to the `automation/` directory.

### Optional protection/checks config

```yaml
protector_enabled: true    # true/false, top-level: applies to server + every client, so they can't disagree
protector: WibuModelProtection   # which protector to activate, by its name; WibuModelProtection
                                 # also enables the wibu_protector Ansible role (see "WIBU Protection setup")

wb_protector_cfg:          # only used with protector: WibuModelProtection; may be omitted
  encryption_license_hosts: [model_trainer_1]     # get encryption.wbc + the reader for encrypted model upload
  model_license_hosts: [smile-server, inference_runner_1]   # get model.wbc (server: for the model checks)

server:
  enabled_model_checks: [PickleScanCheck]      # list of check names; unset = all discovered checks active
  enabled_data_checks: [ExampleOutlierCheck]   # same

clients:
  - name: data_writer_1
    enabled_checks: [ExampleClientInputCheck]  # list of check names; unset = all discovered checks active
    decrypt_once: true                         # true/false, client-only perf knob; see main README
    model_cache: true                          # true/false, in-memory cache for this process
    model_disk_cache: true                     # true/false, persist to disk + prefer it over the
                                                # network when present — enables offline use
    model_disk_cache_dir: /opt/smile/model_cache  # default: ~/.smile/model_cache on the client machine
```

A "check name" is the value its `name` property returns (usually matches the class name). A name only takes effect if its file was deployed to the matching directory — either built into the repo, or copied there via `checks_dir` (see [above](#the-one-config-file)):

| Checks | `checks_dir` config key | Deployed to |
|--------|--------------------------|-------------|
| Client | `clients[].checks_dir` | `/opt/smile/client/checks/model_input_checks/` |
| Server model | `server.checks_dir` | `/opt/smile/service/checks/model_checks/` |
| Server data | `server.checks_dir` | `/opt/smile/service/checks/data_checks/` |

`protector_enabled` looks for a class under `shared/model_protector/` (not configurable via `checks_dir` — it's part of the core repo).
If more than one protector is present there, `protector` must name the one to use (its `name` property,
the class name by default); otherwise client and server refuse to start.

## What Happens During Setup

```
./setup.sh --all
     │
     ├── Step 1: --provision  (Docker only)
     │     Builds the smile-node image, creates the smile-net network,
     │     starts one container per machine with SSH exposed on mapped ports.
     │
     ├── Step 2: --prepare
     │     Reads config.yaml →
     │       - Writes crypto_setup/config.yaml (server CN + client names/roles)
     │       - Regenerates ALL certificates (wipes old ones first)
     │       - Writes ansible/inventory.yml (SSH addresses + per-host vars)
     │
     └── Step 3: --deploy  (Ansible)
           For every machine:
             - Bootstraps Python if not present
             - rsyncs the SMILE repo to /opt/smile/  (excludes venv, .git, old certs)
             - Creates a Python venv, pip-installs requirements.txt
             - Wibu only (protector: WibuModelProtection): installs CodeMeter/AxProtector .debs,
               starts CodeMeter, imports the .wbc licenses of this host, builds the reader
               on encryption-license hosts
             - Copies CA cert + own cert+key + all peer public certs to /opt/smile/crypto_setup/certs/
             - Installs extra_requirements if defined
             - Server: templates start_service.sh, copies checks_dir if set, starts uvicorn (0.0.0.0:8000, mTLS)
             - Client: writes /opt/smile/.env  with SERVICE_URL + cert paths + identity
             - Client: copies app_dir → /opt/smile/app/  (if set)
             - Client: copies checks_dir into client/checks/  (if set)
             - Client: runs startup_script  (if set)
```

## What Each Machine Gets

**Server** (`/opt/smile/`):
```
/opt/smile/
├── service/              # FastAPI app
├── crypto_setup/certs/
│   ├── ca.pem
│   ├── smile-server.pem  # server cert (CN = server.host from config)
│   └── smile-server.key
├── venv/
├── data/                 # SQLite database
└── start_service_deployed.sh
```

**Client** (`/opt/smile/`):
```
/opt/smile/
├── client/               # SMILE client library
├── crypto_setup/certs/
│   ├── ca.pem
│   ├── data_writer_1.pem # this machine's cert (+ all peer certs for signature verification)
│   └── data_writer_1.key
├── venv/
├── .env                  # service discovery + cert paths
└── app/                  # your application code (from app_dir)
    ├── app.py
    └── run.sh
```

**`/opt/smile/.env`** (read by your application):
```bash
SERVICE_URL=https://smile-server:8000

SERVICE_CA_CERT=/opt/smile/crypto_setup/certs/ca.pem
SERVICE_CLIENT_CERT=/opt/smile/crypto_setup/certs/data_writer_1.pem
SERVICE_CLIENT_KEY=/opt/smile/crypto_setup/certs/data_writer_1.key

SMILE_IDENTITY=data_writer_1
SMILE_CERTS_DIR=/opt/smile/crypto_setup/certs
SMILE_DEPLOY_DIR=/opt/smile
VENV_ACTIVATE=/opt/smile/venv/bin/activate

# only present if set in config.yaml (see "Optional protection/checks config" below)
SMILE_PROTECTOR_ENABLED=true
SMILE_ENABLED_CLIENT_CHECKS=ExampleClientInputCheck
SMILE_DECRYPT_ONCE=true
SMILE_MODEL_CACHE=true
SMILE_MODEL_DISK_CACHE=true
SMILE_MODEL_DISK_CACHE_DIR=/opt/smile/model_cache
```

**Using it in your application** (see [example_pipeline/data_writer/app.py](example_pipeline/data_writer/app.py)):
```python
import os
from client import SMILEClient

client = SMILEClient(
    identity_name=os.environ["SMILE_IDENTITY"],
    crypto_dir=os.environ["SMILE_CERTS_DIR"],
    base_url=os.environ["SERVICE_URL"],
)
```

**Using it in a startup script** (see [example_pipeline/data_writer/run.sh](example_pipeline/data_writer/run.sh)):
```bash
#!/bin/bash
set -a; source /opt/smile/.env; set +a
source "$VENV_ACTIVATE"
python /opt/smile/app/app.py
```

## Verification

### Full end-to-end
```bash
./example_pipeline/run_pipeline.sh
```
Runs data collection → model training → inference in sequence across three machines. If all steps pass, every machine successfully authenticated with the server over mTLS HTTPS.

### mTLS-specific checks
```bash
./verify_mtls.sh
```
Runs three targeted checks from inside a client container:

| Check | What it proves |
|-------|----------------|
| Server certificate | Cert CN matches `server.host`, signed by our CA |
| Connection with client cert | HTTPS works end-to-end |
| Connection without client cert | Server rejects it — mTLS is actually enforced |

### Selective re-deploy
```bash
./setup.sh --prepare --deploy   # regenerate certs + redeploy (containers already up)
./setup.sh --deploy             # redeploy only (certs already generated)
```

## Switching to Real Machines

1. Set `provision_mode: ssh` in `config.yaml`
2. Set `ssh_host` / `ssh_port` / `ssh_user` / `ssh_password` (or `ssh_key_file`) to the real machine addresses
3. Set `server.host` to the hostname/IP that clients will use to reach the server over HTTPS — this becomes the server TLS cert's CN/SAN
4. Run `./setup.sh --prepare --deploy` (skip `--provision`)

The `docker:` block under each machine is ignored when `provision_mode: ssh`. Everything else (Ansible deployment, cert generation, .env writing) is identical.

## Re-running Parts

| Goal | Command |
|------|---------|
| Full fresh setup | `./setup.sh --all` |
| Full clean reset and rerun | `./teardown.sh && ./setup.sh --all` |
| Containers stopped (e.g. after machine restart) | `./setup.sh --provision --deploy` |
| Regenerate certs + redeploy | `./setup.sh --prepare --deploy` |
| Redeploy code only (no cert regen) | `./setup.sh --deploy` |
| Tear down Docker containers | `./teardown.sh` |
| Deploy a different config | `./setup.sh --config configs/my_pipeline.yaml --all` |

## Implementing Your Own Pipeline

A pipeline is just a config file + a directory of application code per machine. No framework changes needed.

### 1. Create a config file

Copy `config.yaml` to `configs/my_pipeline.yaml` and edit it. Give each machine a unique name, role set, SSH port, and `app_dir` pointing at your application code:

```yaml
provision_mode: docker

server:
  host: my-server
  port: 8000
  ssh_host: 127.0.0.1
  ssh_port: 2230
  ssh_user: root
  ssh_password: password
  docker:
    container_name: my-server
    image_tag: smile-node

clients:
  - name: sensor_node
    roles: [write_data]
    ssh_host: 127.0.0.1
    ssh_port: 2231
    ssh_user: root
    ssh_password: password
    docker:
      container_name: my-sensor
      image_tag: smile-node
    app_dir: my_pipeline/sensor/
    startup_script: run.sh          # auto-executed on deploy

  - name: model_node
    roles: [read_data, write_model, read_model]
    ssh_host: 127.0.0.1
    ssh_port: 2232
    ssh_user: root
    ssh_password: password
    docker:
      container_name: my-model
      image_tag: smile-node
    app_dir: my_pipeline/model/
```

### 2. Write your application code

Each `app_dir` is copied to `/opt/smile/app/` on its machine. A minimal app reads from `.env` and uses `SMILEClient`:

```python
# my_pipeline/sensor/app.py
import os, sys
from pathlib import Path

SMILE_ROOT = Path(os.environ.get("SMILE_DEPLOY_DIR", str(Path(__file__).parent.parent.parent)))
sys.path.insert(0, str(SMILE_ROOT))

from client import SMILEClient

client = SMILEClient(
    identity_name=os.environ["SMILE_IDENTITY"],
    crypto_dir=os.environ["SMILE_CERTS_DIR"],
    base_url=os.environ["SERVICE_URL"],
)

# Create dataset (handle re-runs gracefully)
try:
    client.data.create(name="my_dataset", columns=[{"name": "value", "dtype": "float"}])
except Exception as e:
    if "already exists" in str(e).lower():
        client.data.delete("my_dataset")
        client.data.create(name="my_dataset", columns=[{"name": "value", "dtype": "float"}])
    else:
        raise

dataset = client.data.get("my_dataset")
dataset.add_datapoint({"value": 42.0})
```

Add a `run.sh` next to it if you want it to auto-execute on deploy:

```bash
#!/bin/bash
set -a; source /opt/smile/.env; set +a
source "$VENV_ACTIVATE"
python /opt/smile/app/app.py
```

### 3. Add pipeline-specific checks (optional)

Custom checks let you enforce data quality or model input constraints without touching the core SMILE code. They are discovered automatically by the dynamic loader at runtime.

**Server-side data check** — runs before a data point is stored:

```python
# my_pipeline/server_checks/data_checks/my_check.py
from shared.checks.base import DataQualityCheck

class MyDataCheck(DataQualityCheck):
    def check(self, data: dict) -> tuple[bool, str]:
        if data.get("value", 0) < 0:
            return False, "value must be non-negative"
        return True, ""
```

**Client-side model check** — runs before every model method call:

```python
# my_pipeline/client_checks/model_input_checks/my_check.py
from shared.checks.base import ClientSideCheck
import numpy as np

class MyInputCheck(ClientSideCheck):
    def check(self, X) -> tuple[bool, str]:
        if not isinstance(X, np.ndarray):
            return False, "input must be a numpy array"
        return True, ""
```

Wire them into the config:

```yaml
server:
  checks_dir: my_pipeline/server_checks/

clients:
  - name: model_node
    checks_dir: my_pipeline/client_checks/
```

### 4. Add extra dependencies (optional)

If your pipeline needs packages not in the core `requirements.txt` (e.g. TensorFlow, Pillow):

```
# my_pipeline/requirements.txt
tensorflow-cpu>=2.15.0
Pillow>=10.0.0
```

```yaml
clients:
  - name: model_node
    extra_requirements: my_pipeline/requirements.txt
```

### 5. Deploy and run

```bash
cd automation
./setup.sh --config configs/my_pipeline.yaml --all
```

To tear down just this pipeline:

```bash
./teardown.sh --config configs/my_pipeline.yaml
```

## File Overview

```
automation/
├── config.yaml                     ← example pipeline config
├── configs/                        ← additional pipeline configs (optional)
├── setup.sh                        ← entry point
├── teardown.sh                     ← remove Docker containers + network
├── verify_mtls.sh                  ← mTLS verification checks
├── Dockerfile                      ← Debian + SSH test container image
├── ansible.cfg                     ← Ansible settings
├── scripts/
│   ├── prepare.py                  ← cert generation + inventory writing
│   └── provision.py                ← Docker container provisioning
├── ansible/
│   ├── site.yml                    ← main playbook
│   ├── inventory.yml               ← auto-generated (gitignored)
│   ├── requirements.yml            ← ansible.posix collection
│   ├── group_vars/all.yml          ← shared variables
│   └── roles/
│       ├── smile_common/           ← Python bootstrap, repo sync, venv
│       ├── wibu_protector/         ← optional: CodeMeter runtime, licenses, reader (Wibu only)
│       ├── smile_server/           ← cert deploy, checks, service start
│       └── smile_client/           ← cert deploy, .env, app code, checks
└── example_pipeline/
    ├── run_pipeline.sh             ← run all 3 steps in order
    ├── data_writer/                ← uploads iris training data
    ├── model_trainer/              ← trains + uploads model
    └── inference_runner/           ← downloads model, runs predictions
```
