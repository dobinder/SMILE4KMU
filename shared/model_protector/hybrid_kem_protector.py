import base64
import logging
import os
import pickle
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from cryptography import x509
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from shared import pqcrypto
from shared.model_protection import ModelProtection


class HybridKemProtector(ModelProtection):
    """
    Encrypts models with AES-256-GCM under a random per-model key (DEK). The DEK
    is wrapped for every configured recipient with a hybrid KEM (ECDH
    brainpoolP384r1 + ML-KEM-1024, combined with HKDF-SHA384), using the
    recipients' public keys from their SMILE certificates.

    * Recipients (who may decrypt) are the identities listed in
      SMILE_MODEL_RECIPIENTS (comma separated certificate names whose .pem files
      lie in the crypto dir), e.g. "smile-server,inference_runner_1". The
      server has to be a recipient if it runs model checks.
    * Decrypting uses the private KEM key '<identity>.kem.key' of the identity
      this process runs as (see bind_identity()).
    * The just-in-time lifecycle (decrypt -> run -> wipe, decrypt-once cache)
      is implemented directly on this class (run_secure / _decrypt_and_inflate).

    Integrity and origin of the stored model are covered by the model
    signature of the uploader, not by this class.
    """

    def __init__(self):
        self._decrypt_once = False
        # id(encrypted_bytes) -> (encrypted_bytes, decrypted_model). Keeping the
        # original bytes object alongside the id guards against a stale hit if
        # that id were ever reused for an unrelated object.
        self._plaintext_cache: Dict[int, Tuple[bytes, Any]] = {}
        self._crypto_dir: Optional[Path] = None
        self._identity: Optional[str] = None
        self._kem_key: Optional[pqcrypto.KemKeyPair] = None
        self._recipient_cache: Dict[str, pqcrypto.KemPublic] = {}

    def bind_identity(self, crypto_dir, identity_name: str) -> None:
        self._crypto_dir = Path(crypto_dir)
        self._identity = identity_name
        self._kem_key = None
        self._recipient_cache.clear()

    # ------------------------------------------------------------- lifecycle

    def start(self):
        logging.info("HybridKemProtector: Protection engine started.")

    def stop(self):
        self._plaintext_cache.clear()
        logging.info("HybridKemProtector: Protection engine stopped.")

    def configure(self, decrypt_once: bool = False) -> None:
        """
        decrypt_once=True: decrypt each distinct model at most once and keep
        it in memory for reuse, instead of decrypting/wiping on every call.
        Trades the "always wipe" security posture for speed on repeated calls.
        """
        self._decrypt_once = decrypt_once
        if not decrypt_once:
            self._plaintext_cache.clear()

    def run_secure(self, encrypted_bytes: bytes, method_name: str, *args, **kwargs) -> Any:
        """
        Handles the JIT lifecycle: Decrypt -> Inflate -> Execute -> Wipe.
        When decrypt_once is enabled (see configure()), the inflate step is
        skipped on repeat calls for the same model and the wipe step is
        skipped entirely - the plaintext model is kept in _plaintext_cache
        until stop() or configure(decrypt_once=False) is called.
        """
        if self._decrypt_once:
            cache_key = id(encrypted_bytes)
            cached = self._plaintext_cache.get(cache_key)
            if cached is not None and cached[0] is encrypted_bytes:
                temp_model = cached[1]
            else:
                temp_model = self._decrypt_and_inflate(encrypted_bytes)
                self._plaintext_cache[cache_key] = (encrypted_bytes, temp_model)

            if not hasattr(temp_model, method_name):
                raise AttributeError(f"The decrypted model has no method named '{method_name}'")
            method = getattr(temp_model, method_name)
            logging.info(f"HybridKemProtector: Executing '{method_name}' (decrypt-once cache).")
            return method(*args, **kwargs)

        # Default: Decrypt -> Inflate -> Execute -> Wipe, every call.
        temp_model = self._decrypt_and_inflate(encrypted_bytes)
        try:
            if not hasattr(temp_model, method_name):
                raise AttributeError(f"The decrypted model has no method named '{method_name}'")
            method = getattr(temp_model, method_name)
            logging.info(f"HybridKemProtector: Executing '{method_name}' in secure scope.")
            return method(*args, **kwargs)
        finally:
            # CRITICAL: Remove the plaintext model from the local scope so the
            # unencrypted weights are flagged for garbage collection even if the
            # process persists.
            del temp_model
            logging.debug("HybridKemProtector: Secure scope cleared.")

    def _decrypt_and_inflate(self, encrypted_bytes: bytes) -> Any:
        """Decrypt into a temporary byte buffer and re-inflate the Python
        object. Note: this is where the model 'exists' in RAM in plaintext."""
        raw_bytes = self._unprotect(encrypted_bytes)
        try:
            return pickle.loads(raw_bytes)
        except Exception as e:
            logging.error("HybridKemProtector: Failed to deserialize decrypted model.")
            raise RuntimeError(
                "Decryption/Deserialization failed. Check key consistency. "
                "This can also happen if the client and server (or two "
                "clients) have inconsistent protector configuration."
            ) from e

    def run_secure_model_check(self, protected_bytes, check_func_callback):
        # Temporary decryption in local memory, hand the raw bytes to the check,
        # then drop the reference.
        raw_bytes = self._unprotect(protected_bytes)
        try:
            passed, reason = check_func_callback(raw_bytes)
            return passed, reason
        finally:
            del raw_bytes

    # ------------------------------------------------------------------ keys

    def _require_bound(self) -> Path:
        if self._crypto_dir is None or self._identity is None:
            raise RuntimeError("HybridKemProtector is not bound to an identity (bind_identity() was not called).")
        return self._crypto_dir

    def _own_kem_key(self) -> pqcrypto.KemKeyPair:
        if self._kem_key is None:
            path = self._require_bound() / f"{self._identity}.kem.key"
            self._kem_key = pqcrypto.load_kem_key(path)
        return self._kem_key

    @staticmethod
    def _recipient_names() -> List[str]:
        names = [n.strip() for n in os.environ.get("SMILE_MODEL_RECIPIENTS", "").split(",") if n.strip()]
        if not names:
            raise RuntimeError(
                "SMILE_MODEL_RECIPIENTS is not set: it lists the identities (certificate names) "
                "that may decrypt the model, e.g. 'smile-server,inference_runner_1'."
            )
        return names

    def _recipient_kem(self, name: str) -> pqcrypto.KemPublic:
        """Public KEM key of a recipient, authenticated through the CA (classic + ML-DSA)."""
        if name not in self._recipient_cache:
            crypto_dir = self._require_bound()
            ca_cert = x509.load_pem_x509_certificate((crypto_dir / "ca.pem").read_bytes())
            ca_pq = pqcrypto.load_ca_pq_public_for(crypto_dir / "ca.pem")
            cert = x509.load_pem_x509_certificate((crypto_dir / f"{name}.pem").read_bytes())
            keys = pqcrypto.peer_keys_from_certificate(cert, ca_cert, ca_pq)
            self._recipient_cache[name] = keys.kem
        return self._recipient_cache[name]

    # -------------------------------------------------------------- envelope

    _HEADER = {"v": 2, "alg": "AES-256-GCM", "kem": "ECDH-brainpoolP384r1+ML-KEM-1024"}

    def protect_model(self, model_bytes: bytes) -> bytes:
        logging.info("HybridKemProtector: encrypting model for the configured recipients.")
        aad = pqcrypto.canonical_json(self._HEADER)
        dek = AESGCM.generate_key(bit_length=256)
        nonce = os.urandom(12)
        ciphertext = AESGCM(dek).encrypt(nonce, model_bytes, aad)

        recipients = {}
        for name in self._recipient_names():
            context = aad + b"\x00" + name.encode("utf-8")
            kek, eph_spki, mlkem_ct = pqcrypto.kem_encapsulate(self._recipient_kem(name), context)
            wrap_nonce = os.urandom(12)
            recipients[name] = {
                "eph": base64.b64encode(eph_spki).decode(),
                "kem_ct": base64.b64encode(mlkem_ct).decode(),
                "nonce": base64.b64encode(wrap_nonce).decode(),
                "wrapped": base64.b64encode(AESGCM(kek).encrypt(wrap_nonce, dek, context)).decode(),
            }
        return pqcrypto.canonical_json({
            **self._HEADER,
            "nonce": base64.b64encode(nonce).decode(),
            "ct": base64.b64encode(ciphertext).decode(),
            "recipients": recipients,
        })

    def _unprotect(self, protected_bytes: bytes) -> bytes:
        import json
        try:
            env = json.loads(protected_bytes)
            header = {k: env[k] for k in self._HEADER}
            if header != self._HEADER:
                raise ValueError("unsupported envelope version or algorithm")
            aad = pqcrypto.canonical_json(header)
            entry = env["recipients"].get(self._identity)
            if entry is None:
                raise PermissionError(f"identity '{self._identity}' is not a recipient of this model")
            b64 = base64.b64decode
            context = aad + b"\x00" + self._identity.encode("utf-8")
            kek = pqcrypto.kem_decapsulate(self._own_kem_key(), b64(entry["eph"]), b64(entry["kem_ct"]), context)
            dek = AESGCM(kek).decrypt(b64(entry["nonce"]), b64(entry["wrapped"]), context)
            return AESGCM(dek).decrypt(b64(env["nonce"]), b64(env["ct"]), aad)
        except PermissionError:
            raise
        except (InvalidTag, ValueError, KeyError, TypeError) as e:
            raise RuntimeError(f"HybridKemProtector: cannot decrypt model ({type(e).__name__}: {e})") from e
