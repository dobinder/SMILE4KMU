"""
Hybrid (classical + post-quantum) signatures and certificate binding.

Design, following BSI TR-02102-1 (2026-01):

* Every application-level signature is a *pair*: ECDSA over brainpoolP384r1
  with SHA-384 plus ML-DSA-65 (hedged, "pure"). Both must verify.
* The ML-DSA public key of an identity is carried in a non-critical X.509
  extension. The extension also carries an ML-DSA-87 signature of the CA that
  binds the ML-DSA key to the classical certificate, so an identity is
  authenticated by a classical *and* a post-quantum signature of the CA.
* Each signature is bound to its purpose via a context string (domain
  separation). Signed objects additionally contain the resource they belong to.

Signature envelope (base64 of this JSON, stored in the existing
``signature`` columns)::

    {"v":2,"alg":["ecdsa-brainpoolP384r1-sha384","ML-DSA-65"],"sig":[<b64>,<b64>]}
"""
import base64
import hashlib
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.x509.oid import ExtendedKeyUsageOID

try:
    import oqs
except ImportError as e:  # pragma: no cover - environment problem
    raise ImportError(
        "liboqs-python (module 'oqs') is required for post-quantum signatures."
    ) from e

SIGNATURE_VERSION = 2
CLASSIC_ALG = "ecdsa-brainpoolP384r1-sha384"
PQ_ALG_LEAF = "ML-DSA-65"
PQ_ALG_CA = "ML-DSA-87"
KEM_MLKEM_ALG = "ML-KEM-1024"
CONTEXT_PREFIX = "SMILE-v2/"
CERT_BINDING_CONTEXT = CONTEXT_PREFIX + "cert-binding"

# TODO: replace by an OID from an arc owned by the project. 2.999 is the
# ASN.1 "example" arc and must not be used in production.
PQ_EXT_OID = x509.ObjectIdentifier("2.999.1.1")

CA_PQ_KEY_FILE = "ca.pq.key"
CA_PQ_PUB_FILE = "ca.pq.pub"
CODE_SIGNING_IDENTITY = "code_signing"


class CertificateTrustError(Exception):
    """A certificate failed the hybrid trust checks."""


# ---------------------------------------------------------------- encoding

def canonical_json(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(data: str) -> bytes:
    return base64.b64decode(data, validate=True)


def _classic_message(context: str, message: bytes) -> bytes:
    return b"SMILE-v2\x00" + context.encode("utf-8") + b"\x00" + message


# -------------------------------------------------------------------- keys

@dataclass
class PQKeyPair:
    alg: str
    public: bytes
    secret: Optional[bytes] = None


@dataclass
class HybridSigner:
    classic_key: ec.EllipticCurvePrivateKey
    pq: PQKeyPair


@dataclass
class KemPublic:
    """Public key of the hybrid KEM: ECDH (brainpoolP384r1) + ML-KEM-1024."""
    ec_public: ec.EllipticCurvePublicKey
    mlkem_alg: str
    mlkem_public: bytes


@dataclass
class KemKeyPair:
    ec_key: ec.EllipticCurvePrivateKey
    mlkem_alg: str
    mlkem_public: bytes
    mlkem_secret: bytes

    @property
    def public(self) -> KemPublic:
        return KemPublic(self.ec_key.public_key(), self.mlkem_alg, self.mlkem_public)


@dataclass
class PeerKeys:
    """Public keys of an identity, as authenticated through its certificate."""
    classic_public: ec.EllipticCurvePublicKey
    pq_alg: str
    pq_public: bytes
    kem: Optional[KemPublic] = None


def generate_classic_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.BrainpoolP384R1())


def generate_pq_keypair(alg: str) -> PQKeyPair:
    with oqs.Signature(alg) as sig:
        public = sig.generate_keypair()
        return PQKeyPair(alg=alg, public=bytes(public), secret=bytes(sig.export_secret_key()))


def _write_private(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.chmod(path, 0o600)


def save_classic_key(key: ec.EllipticCurvePrivateKey, path: Path) -> None:
    _write_private(path, key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ))


def load_classic_key(path: Path) -> ec.EllipticCurvePrivateKey:
    key = serialization.load_pem_private_key(Path(path).read_bytes(), password=None)
    _require_brainpool(key.public_key())
    return key


def save_pq_key(pair: PQKeyPair, path: Path) -> None:
    _write_private(path, json.dumps(
        {"alg": pair.alg, "public": _b64(pair.public), "secret": _b64(pair.secret)}
    ).encode("utf-8"))


def load_pq_key(path: Path) -> PQKeyPair:
    d = json.loads(Path(path).read_bytes())
    return PQKeyPair(alg=d["alg"], public=_unb64(d["public"]), secret=_unb64(d["secret"]))


def save_pq_public(pair: PQKeyPair, path: Path) -> None:
    Path(path).write_text(json.dumps({"alg": pair.alg, "public": _b64(pair.public)}))


def load_pq_public(path: Path) -> PQKeyPair:
    d = json.loads(Path(path).read_text())
    return PQKeyPair(alg=d["alg"], public=_unb64(d["public"]))


def load_signer(classic_key_path: Path) -> HybridSigner:
    """Loads '<name>.key' and the matching '<name>.pq.key'."""
    classic_key_path = Path(classic_key_path)
    return HybridSigner(
        classic_key=load_classic_key(classic_key_path),
        pq=load_pq_key(classic_key_path.with_suffix(".pq.key")),
    )


def generate_kem_keypair() -> KemKeyPair:
    with oqs.KeyEncapsulation(KEM_MLKEM_ALG) as kem:
        public = bytes(kem.generate_keypair())
        return KemKeyPair(generate_classic_key(), KEM_MLKEM_ALG, public, bytes(kem.export_secret_key()))


def save_kem_key(pair: KemKeyPair, path: Path) -> None:
    ec_pem = pair.ec_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    _write_private(path, json.dumps({
        "ec": ec_pem.decode("ascii"), "mlkem_alg": pair.mlkem_alg,
        "mlkem_public": _b64(pair.mlkem_public), "mlkem_secret": _b64(pair.mlkem_secret),
    }).encode("utf-8"))


def load_kem_key(path: Path) -> KemKeyPair:
    d = json.loads(Path(path).read_bytes())
    ec_key = serialization.load_pem_private_key(d["ec"].encode("ascii"), password=None)
    _require_brainpool(ec_key.public_key())
    return KemKeyPair(ec_key, d["mlkem_alg"], _unb64(d["mlkem_public"]), _unb64(d["mlkem_secret"]))


def _require_brainpool(public_key) -> None:
    if not isinstance(public_key, ec.EllipticCurvePublicKey) or not isinstance(public_key.curve, ec.BrainpoolP384R1):
        raise ValueError("Only brainpoolP384r1 keys are accepted.")


# -------------------------------------------------------------- primitives

def _pq_sign(pair: PQKeyPair, message: bytes, context: str) -> bytes:
    with oqs.Signature(pair.alg, pair.secret) as sig:
        return bytes(sig.sign_with_ctx_str(message, context.encode("utf-8")))


def _pq_verify(alg: str, public: bytes, message: bytes, signature: bytes, context: str) -> bool:
    try:
        with oqs.Signature(alg) as sig:
            return bool(sig.verify_with_ctx_str(message, signature, context.encode("utf-8"), public))
    except Exception:
        return False


def _classic_verify(public_key: ec.EllipticCurvePublicKey, message: bytes, signature: bytes) -> bool:
    try:
        public_key.verify(signature, message, ec.ECDSA(hashes.SHA384()))
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


# ------------------------------------------------------------ hybrid sign

def sign_message(signer: HybridSigner, message: bytes, purpose: str) -> str:
    context = CONTEXT_PREFIX + purpose
    classic = signer.classic_key.sign(_classic_message(context, message), ec.ECDSA(hashes.SHA384()))
    pq = _pq_sign(signer.pq, message, context)
    envelope = {
        "v": SIGNATURE_VERSION,
        "alg": [CLASSIC_ALG, signer.pq.alg],
        "sig": [_b64(classic), _b64(pq)],
    }
    return _b64(canonical_json(envelope))


def verify_message(message: bytes, purpose: str, envelope_b64: str, keys: PeerKeys) -> bool:
    """True only if both the classical and the post-quantum signature verify."""
    try:
        envelope = json.loads(_unb64(envelope_b64))
        if not isinstance(envelope, dict) or envelope.get("v") != SIGNATURE_VERSION:
            return False
        # No algorithm agility on the verifying side: exactly this pair.
        if envelope.get("alg") != [CLASSIC_ALG, keys.pq_alg] or keys.pq_alg != PQ_ALG_LEAF:
            return False
        classic_sig, pq_sig = (_unb64(s) for s in envelope["sig"])
    except (ValueError, TypeError, KeyError, AttributeError):
        return False

    context = CONTEXT_PREFIX + purpose
    ok_classic = _classic_verify(keys.classic_public, _classic_message(context, message), classic_sig)
    ok_pq = _pq_verify(keys.pq_alg, keys.pq_public, message, pq_sig, context)
    if not (ok_classic and ok_pq):
        logging.warning("Hybrid signature check failed (classic=%s, pq=%s).", ok_classic, ok_pq)
    return ok_classic and ok_pq


def sign_object(signer: HybridSigner, obj: Dict[str, Any]) -> str:
    """Signs a JSON object. ``obj['purpose']`` selects the signature context."""
    return sign_message(signer, canonical_json(obj), obj["purpose"])


def verify_object(obj: Dict[str, Any], envelope_b64: str, keys: PeerKeys) -> bool:
    purpose = obj.get("purpose")
    if not isinstance(purpose, str):
        return False
    return verify_message(canonical_json(obj), purpose, envelope_b64, keys)


def module_signing_object(filename: str, content: bytes) -> Dict[str, Any]:
    return {"purpose": "module", "file": filename, "sha384": hashlib.sha384(content).hexdigest()}


# ------------------------------------------------------ certificate binding

def _spki_sha384(public_key) -> str:
    der = public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return hashlib.sha384(der).hexdigest()


def _spki(public_key) -> bytes:
    return public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def _binding_statement(subject: x509.Name, classic_public, pq_alg: str, pq_public: bytes, kem: KemPublic, not_after) -> bytes:
    return canonical_json({
        "subject": subject.rfc4514_string(),
        "classic_spki_sha384": _spki_sha384(classic_public),
        "pq_alg": pq_alg,
        "pq_pub_sha384": hashlib.sha384(pq_public).hexdigest(),
        "kem_ec_spki_sha384": hashlib.sha384(_spki(kem.ec_public)).hexdigest(),
        "kem_mlkem_alg": kem.mlkem_alg,
        "kem_mlkem_pub_sha384": hashlib.sha384(kem.mlkem_public).hexdigest(),
        # X.509 stores whole seconds only
        "not_after": not_after.replace(microsecond=0).isoformat(),
    })


def make_pq_extension(ca_pq: PQKeyPair, subject: x509.Name, classic_public, pq: PQKeyPair, kem: KemPublic, not_after) -> x509.UnrecognizedExtension:
    """
    Extension value: the identity's ML-DSA (signing) and hybrid KEM (encryption)
    public keys plus the CA's ML-DSA binding signature over all of them.
    """
    ca_sig = _pq_sign(ca_pq, _binding_statement(subject, classic_public, pq.alg, pq.public, kem, not_after), CERT_BINDING_CONTEXT)
    value = canonical_json({
        "alg": pq.alg, "pub": _b64(pq.public),
        "kem": {"ec": _b64(_spki(kem.ec_public)), "mlkem_alg": kem.mlkem_alg, "mlkem_pub": _b64(kem.mlkem_public)},
        "ca_sig": _b64(ca_sig),
    })
    return x509.UnrecognizedExtension(PQ_EXT_OID, value)


def has_pq_extension(cert: x509.Certificate) -> bool:
    try:
        cert.extensions.get_extension_for_oid(PQ_EXT_OID)
        return True
    except x509.ExtensionNotFound:
        return False


def peer_keys_from_certificate(cert: x509.Certificate, ca_cert: x509.Certificate, ca_pq_public: PQKeyPair) -> PeerKeys:
    """
    Authenticates an identity: classical CA signature on the certificate AND
    ML-DSA CA signature on the binding. Raises CertificateTrustError otherwise.
    """
    try:
        cert.verify_directly_issued_by(ca_cert)
        _require_brainpool(cert.public_key())
        ext = cert.extensions.get_extension_for_oid(PQ_EXT_OID).value
        data = json.loads(ext.value)
        pq = PQKeyPair(alg=data["alg"], public=_unb64(data["pub"]))
        kem_ec = serialization.load_der_public_key(_unb64(data["kem"]["ec"]))
        _require_brainpool(kem_ec)
        kem = KemPublic(kem_ec, data["kem"]["mlkem_alg"], _unb64(data["kem"]["mlkem_pub"]))
        ca_sig = _unb64(data["ca_sig"])
    except x509.ExtensionNotFound as e:
        raise CertificateTrustError("Certificate carries no post-quantum key.") from e
    except Exception as e:
        raise CertificateTrustError(f"Certificate is not issued by the trusted CA or malformed: {e}") from e

    if pq.alg != PQ_ALG_LEAF or kem.mlkem_alg != KEM_MLKEM_ALG or ca_pq_public.alg != PQ_ALG_CA:
        raise CertificateTrustError("Unexpected post-quantum algorithm.")
    statement = _binding_statement(cert.subject, cert.public_key(), pq.alg, pq.public, kem, cert.not_valid_after_utc)
    if not _pq_verify(ca_pq_public.alg, ca_pq_public.public, statement, ca_sig, CERT_BINDING_CONTEXT):
        raise CertificateTrustError("Post-quantum CA signature on the certificate binding is invalid.")
    return PeerKeys(classic_public=cert.public_key(), pq_alg=pq.alg, pq_public=pq.public, kem=kem)


def require_code_signing(cert: x509.Certificate) -> None:
    try:
        eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    except x509.ExtensionNotFound as e:
        raise CertificateTrustError("Certificate has no extended key usage.") from e
    if ExtendedKeyUsageOID.CODE_SIGNING not in eku:
        raise CertificateTrustError("Certificate is not a code signing certificate.")


def load_ca_pq_public_for(ca_cert_path: Path) -> PQKeyPair:
    """The CA's ML-DSA public key lies next to ca.pem as ca.pq.pub."""
    return load_pq_public(Path(ca_cert_path).with_name(CA_PQ_PUB_FILE))


# ------------------------------------------------ signed object definitions

def signed_data_object(dataset_name: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """What a data point signature covers: purpose, target dataset and the row."""
    return {"purpose": "data", "dataset": dataset_name, "data": data}


def signed_model_object(model_id: str, version: str, model_data_b64: str) -> Dict[str, Any]:
    """What a model signature covers: purpose, model id, version and the payload."""
    return {"purpose": "model", "model_id": model_id, "version": version, "model_data_b64": model_data_b64}


# ------------------------------------------------------------- hybrid KEM

def _kem_kek(ss_ec: bytes, ss_pq: bytes, context: bytes, eph_spki: bytes, mlkem_ct: bytes, recipient: KemPublic) -> bytes:
    """
    Combines both shared secrets (concatenation, classical first) with HKDF-SHA384
    in the style of CatKDF (BSI TR-02102-1, 2.2). All public values that
    determine the exchange go into the context, so the result is bound to
    this exact exchange and recipient.
    """
    info = b"SMILE-v2/kem-kek\x00" + context + b"\x00" + b"".join(
        hashlib.sha384(x).digest()
        for x in (eph_spki, mlkem_ct, _spki(recipient.ec_public), recipient.mlkem_public)
    )
    return HKDF(algorithm=hashes.SHA384(), length=32, salt=None, info=info).derive(ss_ec + ss_pq)


def kem_encapsulate(recipient: KemPublic, context: bytes):
    """Returns (kek, ephemeral EC public key as DER, ML-KEM ciphertext)."""
    eph = generate_classic_key()
    eph_spki = _spki(eph.public_key())
    ss_ec = eph.exchange(ec.ECDH(), recipient.ec_public)
    with oqs.KeyEncapsulation(recipient.mlkem_alg) as kem:
        mlkem_ct, ss_pq = kem.encap_secret(recipient.mlkem_public)
    mlkem_ct, ss_pq = bytes(mlkem_ct), bytes(ss_pq)
    return _kem_kek(ss_ec, ss_pq, context, eph_spki, mlkem_ct, recipient), eph_spki, mlkem_ct


def kem_decapsulate(keys: KemKeyPair, eph_spki: bytes, mlkem_ct: bytes, context: bytes) -> bytes:
    eph_public = serialization.load_der_public_key(eph_spki)
    _require_brainpool(eph_public)
    ss_ec = keys.ec_key.exchange(ec.ECDH(), eph_public)
    with oqs.KeyEncapsulation(keys.mlkem_alg, keys.mlkem_secret) as kem:
        ss_pq = bytes(kem.decap_secret(mlkem_ct))
    return _kem_kek(ss_ec, ss_pq, context, eph_spki, mlkem_ct, keys.public)
