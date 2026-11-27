import httpx
import json
import ssl
import logging
from pathlib import Path
from typing import Dict, Any

from cryptography import x509
from cryptography.x509.oid import NameOID

from client.api_error import APIError
from shared import pqcrypto
from shared.pqcrypto import HybridSigner, PeerKeys, CertificateTrustError


def generate_signature(data: Dict[str, Any], signer: HybridSigner) -> str:
    """
    Signs a JSON object with the hybrid scheme (ECDSA brainpoolP384r1/SHA-384 +
    ML-DSA-65). ``data['purpose']`` selects the signature context. The result is
    a base64 string (see shared/pqcrypto.py).
    """
    return pqcrypto.sign_object(signer, data)


class BaseClient:
    """Internal base client for handling authentication and requests."""
    def __init__(self, cert_path: str, key_path: str, ca_path: str, peer_certs_dir: str, base_url: str):
        logging.info(f"BaseClient: Initializing with cert='{cert_path}', key='{key_path}', ca='{ca_path}'")
        
        # TLS 1.3 only (BSI TR-02102-2). Groups, cipher suites and signature
        # algorithms are restricted via OPENSSL_CONF, see crypto_setup/openssl-smile.cnf.
        context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=ca_path)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.load_cert_chain(certfile=cert_path, keyfile=key_path)

        self._http_client = httpx.Client(
            base_url=base_url.rstrip('/'),
            verify=context,
        )

        self.signer: HybridSigner = pqcrypto.load_signer(Path(key_path))
        self.private_key = self.signer.classic_key
        self.public_key = self.private_key.public_key()

        self._ca_cert = x509.load_pem_x509_certificate(Path(ca_path).read_bytes())
        self._ca_pq_public = pqcrypto.load_ca_pq_public_for(Path(ca_path))

        # Load all trusted peer certificates from the specified directory
        self.peer_public_keys = self._load_peer_public_keys(peer_certs_dir)

    def _load_peer_public_keys(self, certs_dir: str) -> Dict[str, PeerKeys]:
        """
        Builds the CN -> public keys store from the certificates in a directory.
        A certificate is only trusted if the CA signed it with both the classical
        and the ML-DSA signature; everything else (CA, server, foreign or
        forged certificates) is skipped.
        """
        key_store: Dict[str, PeerKeys] = {}
        cert_path = Path(certs_dir)
        if not cert_path.is_dir():
            raise ValueError(f"Peer certificate directory not found: {certs_dir}")
        for cert_file in cert_path.glob("*.pem"):
            cert = x509.load_pem_x509_certificate(cert_file.read_bytes())
            if not pqcrypto.has_pq_extension(cert):
                continue
            try:
                keys = pqcrypto.peer_keys_from_certificate(cert, self._ca_cert, self._ca_pq_public)
            except CertificateTrustError as e:
                logging.warning(f"Ignoring untrusted peer certificate '{cert_file.name}': {e}")
                continue
            cn = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value
            key_store[cn] = keys
        return key_store

    def verify_signature(self, data: Dict[str, Any], signature_b64: str, public_key: PeerKeys) -> bool:
        """Verifies a hybrid signature (both the classical and the ML-DSA part must be valid)."""
        return pqcrypto.verify_object(data, signature_b64, public_key)

    def _make_request(self, method: str, endpoint: str, **kwargs) -> Any:
        """Internal method to handle all HTTP requests."""
        try:
            kwargs.setdefault('timeout', 30)
            response = self._http_client.request(method, endpoint, **kwargs)
            response.raise_for_status()
            if response.status_code == 204:
                return None
            return response.json()
        except httpx.HTTPStatusError as e:
            try:
                detail = e.response.json().get("detail", e.response.text)
            except json.JSONDecodeError:
                detail = e.response.text
            raise APIError(status_code=e.response.status_code, detail=detail) from e
        except httpx.RequestError as e:
            raise APIError(status_code=503, detail=f"Connection error: {e}") from e