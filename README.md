# SMILE4KMU-dev

## Project Structure
```
.
├── client/              # Client library
├── service/             # FastAPI service / backend
│   ├── checks/          # modular data / model checks
│   │   ├── data_checks/
│   │   └── model_checks/
├── crypto_setup/        # Certificate generation
├── examples/            # Usage examples (client)
├── automation/          # Automated multi-machine deployment (Ansible)
├── data/                # Database files (gitignored)
└── start_service.sh     # Start production service using uvicorn
```


## Setup
Required Python version: 3.12

```bash
# Create virtual environment
python -m venv venv

# Activate virtual environment
# On Linux/Mac:
source venv/bin/activate
# On Windows:
# venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt
```


### Crypto Certificate Setup
The crypto follows BSI TR-02102 (2026-01) and is hybrid post-quantum:
* Certificates and TLS keys: ECDSA brainpoolP384r1, SHA-384. TLS 1.3 only (`TLS_AES_256_GCM_SHA384`,
  `TLS_AES_128_GCM_SHA256`, `TLS_AES_128_CCM_SHA256`), hybrid ML-KEM key exchange preferred
  (`SecP384r1MLKEM1024`, `SecP256r1MLKEM768`), classical Brainpool/NIST groups as fallback.
* Data, model and module signatures: ECDSA brainpoolP384r1/SHA-384 **and** ML-DSA-65; both must verify.
  Signatures are bound to their purpose and to the dataset / model id + version (`shared/pqcrypto.py`).
* Each client certificate carries the identity's ML-DSA public key plus an ML-DSA-87 signature of the CA
  that binds it to the certificate, so identities are authenticated classically and post-quantum.

Requirements:
* Python linked against **OpenSSL >= 3.5** (hybrid ML-KEM TLS groups), e.g. `python:3.12-slim-trixie` or Alpine >= 3.22.
* `liboqs-python` (ML-DSA). liboqs is built on the first `import oqs`; this needs `git`, `cmake`, `ninja`, a C compiler and the OpenSSL headers.

```bash
# modify crypto_setup/config.yaml if needed (role names seen in service/main.py funcitons)
python crypto_setup/generate_certs.py

# Sign all modular checks (hybrid ECDSA brainpoolP384r1 + ML-DSA-65, code signing identity):
python crypto_setup/sign_module.py service/checks/model_checks/example_model_check.py
python crypto_setup/sign_module.py service/checks/data_checks/example_outlier_check.py
# Signatures will be placed in the same directory. These are required for the service to start.

# TLS policy (TLS 1.3 only, BSI cipher suites, hybrid ML-KEM groups) is applied through OpenSSL.
# start_service.sh sets it for the service; set it for your client process as well:
export OPENSSL_CONF="$(pwd)/crypto_setup/openssl-smile.cnf"
```

Model protection: several protectors exist and one has to be selected with `SMILE_PROTECTOR`.
There is no default — protection stays off until you pick one, and if more than one protector is
present and none is selected the client and server refuse to start rather than choose for you.
* `HybridKemProtector`: AES-256-GCM with a random key per model. That key is wrapped for each recipient with a
  hybrid KEM (ECDH brainpoolP384r1 + ML-KEM-1024, HKDF-SHA384) using the recipients' public keys from their
  certificates. Set `SMILE_MODEL_RECIPIENTS` (comma separated certificate names, e.g.
  `localhost,inference_runner_1`) on the uploading client; the server must be a recipient if it runs model checks.
  Decryption uses the private `<name>.kem.key` of the identity the process runs as (`SMILE_IDENTITY` on the
  server). With the automation, set `protector: HybridKemProtector` and `model_recipients: [...]` in `automation/config.yaml`.
  It protects stored models (database, backups, client disk cache); a recipient that is compromised while running
  still has the plaintext in memory.

Per identity `<name>` the directory `crypto_setup/certs/` contains `<name>.pem` (certificate),
`<name>.key` (ECDSA brainpoolP384r1), `<name>.pq.key` (ML-DSA-65) and `<name>.kem.key` (ECDH + ML-KEM-1024); the CA additionally has
`ca.pq.key` / `ca.pq.pub` (ML-DSA-87). Private keys are written with mode 0600 but are **not**
passphrase-protected yet.

Known open points: private keys need an HSM/TPM or secret store (BSI TR-02102-2, 4.1); the certificate
extension uses the placeholder OID `2.999.1.1` (`shared/pqcrypto.py`) and must get a project-owned OID;
there is no revocation list; signing of pipeline-provided check modules is not automated.


---
**NOTE**

If you want to use the `./start_test_service.sh` script below change server common_name in `crypto_setup/config.yaml` to `localhost`

---


### Wibu Protection Setup
Requirements:
- An active license for AxProtector and CodeMeter (cf. https://www.wibu.com/de/codemeter-software-development-kit-bestellformular.html)
- An active license with product code `1112` for running the protection code and encryption/decryption of the exemplary machine learning model
- Docker installed on the system; Linux: the executing user is member of the `docker` group. If the client or service is executed inside Docker, a Docker-in-Docker setup is required. (Reason: Reading an AxProtector-protected file requires a low-level read outside of Python interpreter processes Currently, this is implemented via a small container solution.)

Commands:
- A usable as is encrypted protector is provided at [shared/model_protector/wibu_model_protector.py](shared/model_protector/wibu_model_protector.py).
- The unencrypted code of the protector is provided at [shared/model_protector/wb-unprotected/wibu_model_protector.py](shared/model_protector/wb-unprotected/wibu_model_protector.py). **Changes** to it require a protection step:
    ```bash
    # Encrypt & protect protector code
    # On Linux:
    export XP_EXE=/usr/share/AxProtector/python_nc/AxProtector.py
    python3 $XP_EXE shared/model_protector/wb-unprotected/encrypt_protector.WibuCpsConf
    # On Windows:
    # $Env:XP_EXE = "C:\Program Files\WIBU-SYSTEMS\AxProtector\Devkit\bin\python_nc\AxProtector.py"
    # python $Env:XP_EXE "shared\model_protector\wb-unprotected\encrypt_protector.WibuCpsConf"
    ```



## Running the Service

### Production
```bash
./start_service.sh
```

### Testing (with clean test database and debug logging)
```bash
# (cleans test database + sets environment variables for test setup)
./start_test_service.sh
```
The Swagger interface can then be accessed at https://127.0.0.1:8000/docs.
However, due to mTLS, the Swagger documentation cannot be accessed from the browser (No secure connection). If necessary, it can be temporarily disabled by calling uvicorn with --ssl-cert-reqs 0 (in start_service.sh / start_test_service.sh), but this will prevent the client/unit tests from running correctly.

## Client usage

See [examples/](examples/) for usage examples.

### Optional env vars

| Var | Value | Default | Effect |
|-----|-------|---------|--------|
| `SMILE_MODEL_CACHE` | `true` / `false` | `false` | Cache `models.get()` results in memory (client) |
| `SMILE_PROTECTOR_ENABLED` | `true` / `false` | `true` | Load a model protector if one is present (client + server) |
| `SMILE_PROTECTOR` | a protector name, e.g. `HybridKemProtector` | none (protection off) | Which protector to activate (client + server). Required when more than one is discovered |
| `SMILE_ENABLED_CLIENT_CHECKS` | check names, comma-separated, e.g. `CheckA,CheckB` | all | Keep only these checks active (client) |
| `SMILE_ENABLED_MODEL_CHECKS` | check names, comma-separated | all | Keep only these checks active (server) |
| `SMILE_ENABLED_DATA_CHECKS` | check names, comma-separated | all | Keep only these checks active (server) |
| `SMILE_DECRYPT_ONCE` | `true` / `false` | `false` | Keep a decrypted model cached instead of re-decrypting every call (client) |
| `SMILE_MODEL_DISK_CACHE` | `true` / `false` | `false` | Persist fetched models to disk and prefer them over the network when present — enables offline use (client) |
| `SMILE_MODEL_DISK_CACHE_DIR` | a directory path | `~/.smile/model_cache` | Where to persist them |

A "check name" is the value its `name` property returns (not the filename or class name, though by convention they match). Checks are only discoverable from these directories:

| Checks | Directory |
|--------|-----------|
| Client | `client/checks/model_input_checks/*.py` |
| Server model | `service/checks/model_checks/*.py` |
| Server data | `service/checks/data_checks/*.py` |

The protector (`SMILE_PROTECTOR_ENABLED`) looks under `shared/model_protector/*.py`. Several may live
there side by side; pick one with `SMILE_PROTECTOR`, using the value of its `name` property (the class
name unless overridden). If exactly one is present it is used without further configuration. If more
than one is present and `SMILE_PROTECTOR` is unset, **both client and server refuse to start** rather
than pick arbitrarily — which protector is active is a security decision, not a directory-order one.

### Anomalib Client

To use the examples in [examples/anomalib](examples/anomalib) you need to:
- restrict the active server-side model checks so `PickleScanCheck` is excluded, by setting
  `export SMILE_ENABLED_MODEL_CHECKS="ExampleModelCheck"` in `start_service.sh` (the line is
  present but commented out, with a different value). Otherwise the AnomalibModel will be
  quarantined. Note this is an allow-list: setting it to an empty value disables *all* model
  checks.
- install anomalib `pip install anomalib`. This is not in the requirements because it will also download torch, cuda and other big python packages.



## Automated Deployment

One config file drives provisioning, mTLS certificate generation, and Ansible deployment across all machines — Docker containers for local testing, real SSH machines for production.

See [automation/README.md](automation/README.md) for full details including multi-pipeline configs, custom checks, and extra dependencies.

```bash
cd automation
./setup.sh --all                          # provision + deploy
./verify_mtls.sh                          # verify mTLS is enforced
./example_pipeline/run_pipeline.sh        # end-to-end pipeline test
./teardown.sh                             # stop test containers
```


## Running Tests

```bash
# Start servicev in test mode 
./start_test_service.sh
# Run all unit tests
python3 -m pytest
```