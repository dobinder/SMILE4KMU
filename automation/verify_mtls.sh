#!/usr/bin/env bash
# =============================================================================
# SMILE4KMU mTLS Verification
#
# Runs from the control machine. Uses docker exec to run checks INSIDE a
# client container so the server is reached over the Docker network.
#
# Three checks:
#   1. Server certificate — correct CN, signed by our CA
#   2. HTTPS with a valid client cert — must succeed
#   3. HTTPS without any client cert — must be rejected (proves mTLS, not just TLS)
#   4. TLS policy (BSI TR-02102-2) — TLS 1.3 with an approved AEAD cipher suite,
#      TLS 1.2 must be refused
#
# Prerequisites: ./setup.sh --all must have completed successfully.
# Usage:
#   cd automation && ./verify_mtls.sh
# =============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG="$SCRIPT_DIR/config.yaml"

GREEN='\033[0;32m'; RED='\033[0;31m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; NC='\033[0m'
pass()  { echo -e "${GREEN}  ✓ PASS${NC}  $*"; }
fail()  { echo -e "${RED}  ✗ FAIL${NC}  $*"; FAILURES=$((FAILURES+1)); }
warn()  { echo -e "${YELLOW}  ! WARN${NC}  $*"; }
FAILURES=0

# --- Parse config (runs on control machine) ----------------------------------
read -r SERVER_HOST SERVER_PORT SERVER_CONTAINER CLIENT_CONTAINER CLIENT_NAME <<< "$(python3 << CFGEOF
import yaml
with open("$CONFIG") as f:
    cfg = yaml.safe_load(f)
s = cfg["server"]
c = cfg["clients"][0]
print(
    s["host"],
    s["port"],
    s.get("docker", {}).get("container_name", "smile-server"),
    c.get("docker", {}).get("container_name", c["name"]),
    c["name"],
)
CFGEOF
)"

CERTS="/opt/smile/crypto_setup/certs"
VENV_PY="/opt/smile/venv/bin/python3"

echo -e "${CYAN}=== mTLS Verification ===${NC}"
echo "  Server    : https://$SERVER_HOST:$SERVER_PORT  (container: $SERVER_CONTAINER)"
echo "  Test from : $CLIENT_CONTAINER  (identity: $CLIENT_NAME)"
echo ""

# --- Prereq 1: deployment check ----------------------------------------------
echo "--- Prereq: checking deployment ---"

DEPLOYED=$(docker exec "$CLIENT_CONTAINER" sh -c "test -f /opt/smile/.env && echo YES || echo NO" 2>&1)
if [[ "$DEPLOYED" != "YES" ]]; then
    echo ""
    echo -e "${RED}ERROR: SMILE has not been deployed to '$CLIENT_CONTAINER'.${NC}"
    echo "  Run:  cd automation && ./setup.sh --prepare --deploy"
    exit 1
fi

VENV_OK=$(docker exec "$CLIENT_CONTAINER" sh -c "test -x $VENV_PY && echo YES || echo NO" 2>&1)
if [[ "$VENV_OK" != "YES" ]]; then
    echo ""
    echo -e "${RED}ERROR: Python venv not found at $VENV_PY in '$CLIENT_CONTAINER'.${NC}"
    echo "  The --deploy step may not have completed. Check: ./setup.sh --deploy"
    exit 1
fi
echo "  Deployment looks good"
echo ""

# --- Prereq 2: service reachability ------------------------------------------
echo "--- Prereq: checking service port ---"

PORT_CHECK=$(docker exec -i "$CLIENT_CONTAINER" python3 - << EOF
import socket
try:
    s = socket.create_connection(("$SERVER_HOST", $SERVER_PORT), timeout=5)
    s.close()
    print("OK")
except Exception as e:
    print(f"FAIL: {type(e).__name__}: {e}")
EOF
)

if [[ "$PORT_CHECK" != "OK" ]]; then
    echo ""
    echo -e "${RED}ERROR: Service is not reachable at $SERVER_HOST:$SERVER_PORT.${NC}"
    echo "  $PORT_CHECK"
    echo ""
    echo "  The service may still be starting. Check the server log:"
    echo "    docker exec $SERVER_CONTAINER cat /var/log/smile_service.log"
    echo ""
    echo "  Or re-run the server deployment:"
    echo "    cd automation && ./setup.sh --deploy"
    exit 1
fi
echo "  Service is reachable at $SERVER_HOST:$SERVER_PORT"
echo ""

# --- Helper: run Python in the client container via stdin (avoids quoting) ---
# Using docker exec -i + stdin heredoc so Python code never passes through
# bash quoting — variables are injected as Python assignments at the top.
container_py() {
    docker exec -i "$CLIENT_CONTAINER" "$VENV_PY" 2>&1
}

# --- Check 1: Server certificate ---------------------------------------------
echo "--- 1. Server certificate (CN, issuer, expiry) ---"

CERT_INFO=$(container_py << PYEOF
SERVER_HOST  = "$SERVER_HOST"
SERVER_PORT  = $SERVER_PORT
CLIENT_CERT  = "$CERTS/$CLIENT_NAME.pem"
CLIENT_KEY   = "$CERTS/$CLIENT_NAME.key"
CA_CERT      = "$CERTS/ca.pem"

import ssl, socket
try:
    ctx = ssl.create_default_context(cafile=CA_CERT)
    ctx.load_cert_chain(CLIENT_CERT, CLIENT_KEY)
    with socket.create_connection((SERVER_HOST, SERVER_PORT), timeout=5) as raw:
        with ctx.wrap_socket(raw, server_hostname=SERVER_HOST) as tls:
            cert = tls.getpeercert()

    cn     = next((v for rdn in cert.get("subject", []) for k, v in rdn if k == "commonName"), "?")
    issuer = next((v for rdn in cert.get("issuer",  []) for k, v in rdn if k == "commonName"), "?")
    expiry = cert.get("notAfter", "?")

    if cn != SERVER_HOST:
        print(f"CN_MISMATCH: got {cn!r}, expected {SERVER_HOST!r}")
    else:
        print(f"CN      = {cn}")
        print(f"Issuer  = {issuer}")
        print(f"Expires = {expiry}")
        print("OK")
except Exception as e:
    print(f"ERROR: {type(e).__name__}: {e}")
PYEOF
)

if echo "$CERT_INFO" | grep -q "^OK$"; then
    pass "Server cert is valid and CN matches '$SERVER_HOST'"
    echo "$CERT_INFO" | grep -v "^OK$" | sed 's/^/      /'
elif echo "$CERT_INFO" | grep -q "^CN_MISMATCH"; then
    fail "Server certificate CN does not match config"
    echo "$CERT_INFO" | sed 's/^/      /'
else
    fail "Server certificate check failed"
    echo "$CERT_INFO" | sed 's/^/      /'
fi

echo ""

# --- Check 2: HTTPS with valid client cert -----------------------------------
echo "--- 2. HTTPS with client cert (should succeed) ---"

RESULT_WITH=$(container_py << PYEOF
SERVER_URL  = "https://$SERVER_HOST:$SERVER_PORT/"
CLIENT_CERT = "$CERTS/$CLIENT_NAME.pem"
CLIENT_KEY  = "$CERTS/$CLIENT_NAME.key"
CA_CERT     = "$CERTS/ca.pem"

import httpx, ssl
try:
    ctx = ssl.create_default_context(cafile=CA_CERT)
    ctx.load_cert_chain(CLIENT_CERT, CLIENT_KEY)
    with httpx.Client(verify=ctx, timeout=5) as client:
        r = client.get(SERVER_URL)
    print(f"HTTP {r.status_code}")
except Exception as e:
    print(f"ERROR: {type(e).__name__}: {e}")
PYEOF
)

if echo "$RESULT_WITH" | grep -qE "^HTTP [0-9]+"; then
    pass "Connection with client cert returned $RESULT_WITH"
else
    fail "Connection with client cert failed: $RESULT_WITH"
fi

echo ""

# --- Check 3: HTTPS without client cert (mTLS enforcement check) -------------
echo "--- 3. HTTPS without client cert (should be rejected) ---"

RESULT_WITHOUT=$(container_py << PYEOF
SERVER_URL = "https://$SERVER_HOST:$SERVER_PORT/"
CA_CERT    = "$CERTS/ca.pem"

import httpx, ssl
try:
    ctx = ssl.create_default_context(cafile=CA_CERT)
    with httpx.Client(verify=ctx, timeout=5) as client:
        client.get(SERVER_URL)
    print("NOT_REJECTED")
except httpx.RemoteProtocolError as e:
    print(f"REJECTED RemoteProtocolError: {e}")
except Exception as e:
    # SSLError, ConnectError, etc — all mean the server refused the connection
    print(f"REJECTED {type(e).__name__}: {e}")
PYEOF
)

if echo "$RESULT_WITHOUT" | grep -q "^REJECTED"; then
    pass "Connection without client cert was correctly rejected"
    echo "$RESULT_WITHOUT" | sed 's/^REJECTED //' | sed 's/^/      /'
else
    fail "Server did NOT reject a connection with no client cert — mTLS is not enforced"
    echo "      $RESULT_WITHOUT"
fi

echo ""

# --- Check 4: TLS policy (BSI TR-02102-2) ------------------------------------
echo "--- 4. TLS policy: TLS 1.3 only, approved cipher suites ---"

TLS_POLICY=$(container_py << PYEOF
SERVER_HOST = "$SERVER_HOST"
SERVER_PORT = $SERVER_PORT
CLIENT_CERT = "$CERTS/$CLIENT_NAME.pem"
CLIENT_KEY  = "$CERTS/$CLIENT_NAME.key"
CA_CERT     = "$CERTS/ca.pem"

import ssl, socket

def connect(max_version=None):
    ctx = ssl.create_default_context(cafile=CA_CERT)
    ctx.load_cert_chain(CLIENT_CERT, CLIENT_KEY)
    if max_version:
        ctx.maximum_version = max_version
    with socket.create_connection((SERVER_HOST, SERVER_PORT), timeout=5) as raw:
        with ctx.wrap_socket(raw, server_hostname=SERVER_HOST) as tls:
            return tls.version(), tls.cipher()[0]

APPROVED = {"TLS_AES_128_GCM_SHA256", "TLS_AES_256_GCM_SHA384", "TLS_AES_128_CCM_SHA256"}
try:
    version, cipher = connect()
    print(f"NEGOTIATED {version} {cipher}")
    print("OK_13" if version == "TLSv1.3" and cipher in APPROVED else "BAD_PARAMS")
except Exception as e:
    print(f"ERROR: {type(e).__name__}: {e}")
try:
    connect(ssl.TLSVersion.TLSv1_2)
    print("TLS12_ACCEPTED")
except Exception as e:
    print(f"TLS12_REFUSED {type(e).__name__}")
PYEOF
)

if echo "$TLS_POLICY" | grep -q "^OK_13$"; then
    pass "$(echo "$TLS_POLICY" | grep '^NEGOTIATED' | sed 's/^NEGOTIATED //') (approved by TR-02102-2)"
else
    fail "Negotiated TLS parameters are not TLS 1.3 with an approved cipher suite"
    echo "$TLS_POLICY" | sed 's/^/      /'
fi
if echo "$TLS_POLICY" | grep -q "^TLS12_REFUSED"; then
    pass "TLS 1.2 handshake was refused"
else
    fail "Server accepted a TLS 1.2 handshake (is OPENSSL_CONF set for the service?)"
fi

echo ""

# --- Summary -----------------------------------------------------------------
if [[ $FAILURES -eq 0 ]]; then
    echo -e "${GREEN}=== All checks passed — mTLS is working correctly ===${NC}"
    exit 0
else
    echo -e "${RED}=== $FAILURES check(s) failed ===${NC}"
    exit 1
fi
