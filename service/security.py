import json
from typing import Dict, Any, List
import base64

import os
from pathlib import Path
import logging
from fastapi import Request, HTTPException, Depends, status
from pydantic import BaseModel
from dotenv import load_dotenv

from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.backends import default_backend

from shared import pqcrypto
from shared.pqcrypto import PeerKeys, CertificateTrustError

from uvicorn.protocols.http.httptools_impl import HttpToolsProtocol

# workaround to access SSL data (access client role)
old_on_url = HttpToolsProtocol.on_url
def new_on_url(self,url):
    old_on_url(self, url)
    self.scope['transport'] = self.transport
HttpToolsProtocol.on_url = new_on_url

PROJECT_ROOT = Path(__file__).parent.parent
_CA_CERT = None
_CA_PQ_PUBLIC = None
_CODE_SIGNING_KEYS = None


def _ca_cert_path() -> Path | None:
    load_dotenv(PROJECT_ROOT / ".env")
    ca_cert_file_path = os.environ.get("CA_CERT_PATH")
    if not ca_cert_file_path or not Path(ca_cert_file_path).exists():
        logging.error(f"CRITICAL: CA_CERT_PATH env var not set or file not found at '{ca_cert_file_path}'.")
        return None
    return Path(ca_cert_file_path)


def get_trust_anchor():
    """
    Loads the CA certificate (path from CA_CERT_PATH) and the CA's ML-DSA public
    key (ca.pq.pub next to it). Returns (ca_cert, ca_pq_public) or (None, None).
    Cached after the first successful call.
    """
    global _CA_CERT, _CA_PQ_PUBLIC
    if _CA_CERT is not None:
        return _CA_CERT, _CA_PQ_PUBLIC
    path = _ca_cert_path()
    if path is None:
        return None, None
    try:
        ca_cert = x509.load_pem_x509_certificate(path.read_bytes())
        ca_pq_public = pqcrypto.load_ca_pq_public_for(path)
    except Exception as e:
        logging.error(f"CRITICAL: cannot load CA trust anchor from '{path}': {e}")
        return None, None
    _CA_CERT, _CA_PQ_PUBLIC = ca_cert, ca_pq_public
    logging.info(f"CA trust anchor (classic + ML-DSA) loaded from '{path}'.")
    return _CA_CERT, _CA_PQ_PUBLIC


def get_code_signing_keys() -> PeerKeys | None:
    """
    Keys of the code signing identity (code_signing.pem next to the CA
    certificate), authenticated by the CA (classic + ML-DSA) and checked for
    the code signing key usage. Used to verify signed check modules.
    """
    global _CODE_SIGNING_KEYS
    if _CODE_SIGNING_KEYS is not None:
        return _CODE_SIGNING_KEYS
    ca_cert, ca_pq_public = get_trust_anchor()
    if ca_cert is None:
        return None
    cert_path = _ca_cert_path().with_name(f"{pqcrypto.CODE_SIGNING_IDENTITY}.pem")
    try:
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
        pqcrypto.require_code_signing(cert)
        _CODE_SIGNING_KEYS = pqcrypto.peer_keys_from_certificate(cert, ca_cert, ca_pq_public)
    except Exception as e:
        logging.error(f"CRITICAL: code signing certificate '{cert_path}' is not trustworthy: {e}")
        return None
    return _CODE_SIGNING_KEYS


class ClientInfo(BaseModel):
    """Pydantic model to hold authenticated client information."""
    common_name: str
    roles: List[str]
    certificate: x509.Certificate
    signing_keys: PeerKeys

    class Config:
        arbitrary_types_allowed = True


def get_client_info(request: Request) -> ClientInfo:
    """
    FastAPI dependency to extract, parse, and validate the client certificate
    from the mTLS handshake.
    """

    ssl_object = request.scope.get("transport", {}).get_extra_info("ssl_object")

    if not ssl_object:
        logging.error("Client certificate not found in request scope. mTLS handshake may have failed at the Uvicorn level.")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Client certificate required.",
        )

    try:
        # Get the peer certificate in binary DER format
        cert_der = ssl_object.getpeercert(binary_form=True)
        if not cert_der:
             raise ValueError("getpeercert(binary_form=True) returned None")

        # Load the DER-encoded certificate
        cert = x509.load_der_x509_certificate(cert_der, default_backend())
        logging.info("Client certificate found and loaded successfully.")
        
        # Extract Common Name (CN)
        common_name = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value
        
        # Extract roles from Organizational Units (OUs)
        roles = [attr.value for attr in cert.subject.get_attributes_for_oid(NameOID.ORGANIZATIONAL_UNIT_NAME)]

        ca_cert, ca_pq_public = get_trust_anchor()
        if ca_cert is None:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Server has no CA trust anchor.")
        try:
            signing_keys = pqcrypto.peer_keys_from_certificate(cert, ca_cert, ca_pq_public)
        except CertificateTrustError as e:
            logging.error(f"Client certificate rejected: {e}")
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Client certificate rejected: {e}")

        logging.info(f"Successfully parsed certificate for CN='{common_name}' with roles={roles}")
        return ClientInfo(common_name=common_name, roles=roles, certificate=cert, signing_keys=signing_keys)

    except HTTPException:
        raise

    except Exception as e:
        logging.error(f"Failed to parse client certificate: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid or malformed client certificate: {e}",
        )


def require_role(required_role: str):
    """
    Dependency factory that returns a dependency to check for a specific role.
    """
    def role_checker(client: ClientInfo = Depends(get_client_info)):
        if required_role not in client.roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission denied: role '{required_role}' is required.",
            )
        return client
    return role_checker


def verify_signature(data: Dict[str, Any], signature_b64: str, public_key: PeerKeys) -> bool:
    """
    Verifies a hybrid (ECDSA brainpoolP384r1 + ML-DSA-65) signature over a JSON
    object. ``data['purpose']`` selects the signature context; both signatures
    must be valid.
    """
    return pqcrypto.verify_object(data, signature_b64, public_key)


def verify_file_signature(file_name: str, file_content: bytes, signature_b64: str, public_key: PeerKeys) -> bool:
    """Verifies the hybrid signature of a Python module (see crypto_setup/sign_module.py)."""
    return pqcrypto.verify_object(
        pqcrypto.module_signing_object(file_name, file_content), signature_b64, public_key
    )
