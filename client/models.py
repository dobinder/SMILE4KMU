import pickle
import base64
import json
import os
from pathlib import Path
from typing import Callable, Dict, Any, List, Optional, Tuple
import logging

from client.base import BaseClient, generate_signature
from shared.pqcrypto import signed_model_object
from client.api_error import APIError
from client.checks.base import ClientSideCheck
from client.config import get_model_cache_enabled, get_model_disk_cache_enabled, get_model_disk_cache_dir
from shared.model_protection import ModelProtection


class ProtectedModel:
    """
    A wrapper around a deserialized model object that provides a security
    layer for method execution.
    """
    def __init__(
            self, 
            model_object: Any, 
            model_id: str, 
            version: str, 
            client_checks: List[ClientSideCheck],
            protector: Optional[ModelProtection]  = None
        ):
        self._model_object = model_object
        self._model_id = model_id
        self._version = version
        self._checks = client_checks
        self._protector = protector
        logging.info(f"ProtectedModel for '{model_id}:{version}' using {len(self._checks)} client-side checks.")

    def __getattr__(self, name: str) -> Any:
        """
        Intercepts attribute access and enforces protector consistency.
        """
        # 1. Determine the state
        is_protected = isinstance(self._model_object, bytes)
        has_protector = self._protector is not None

        # 2. Check for "The Brick" State: Bytes exist but no way to decrypt them
        if is_protected and not has_protector:
            error_msg = (
                f"Model '{self._model_id}' is in a protected state (bytes), "
                "but no Protector is loaded. Cannot execute methods. "
                "This can happen if SMILE_PROTECTOR_ENABLED (or protector "
                "presence) is inconsistent between the client and whatever "
                "produced this model."
            )
            logging.critical(error_msg)
            raise RuntimeError(error_msg)

        # 3. CASE: Protected Execution
        if is_protected:
            # We skip the getattr check on the bytes and return the wrapper.
            # The protector will verify if 'name' exists after decryption.
            return self._create_checked_method(name)

        # 4. CASE: Standard Execution (Live Object)
        # Here self._model_object is a real model
        try:
            attr = getattr(self._model_object, name)
        except AttributeError:
            logging.error(f"Model '{self._model_id}' has no attribute '{name}'")
            raise

        if callable(attr):
            return self._create_checked_method(name, original_attr=attr)
        
        return attr

    def _create_checked_method(self, name: str, original_attr: Optional[Callable] = None):
        def checked_method(*args, **kwargs) -> Any:
            # Security Checks (Always run first)
            for check in self._checks:
                is_ok, reason = check.check(*args, **kwargs)
                if not is_ok:
                    raise ValueError(f"Blocked by {check.name}: {reason}")

            # Routing to the correct execution engine
            if self._protector:
                # Protector handles the JIT lifecycle (Decrypt -> Load -> Call -> Wipe)
                return self._protector.run_secure(self._model_object, name, *args, **kwargs)
            
            # Standard direct call
            return original_attr(*args, **kwargs)
            
        return checked_method

class ModelAPI:
    """Handles all model-related API interactions."""
    def __init__(
            self,
            client: BaseClient,
            client_checks: List[ClientSideCheck],
            protector: Optional[ModelProtection] = None
        ):
        self._client = client
        self._client_checks = client_checks
        self._protector = protector
        self._cache_enabled = get_model_cache_enabled()
        # Cache stores the raw model object/bytes keyed by (model_id, version).
        # When enabled, the same object is handed out to every caller in the
        # process - if the model has mutable state, that state is shared.
        self._cache: Dict[Tuple[str, str], Any] = {}
        self._disk_cache_enabled = get_model_disk_cache_enabled()
        self._disk_cache_dir = get_model_disk_cache_dir()

    def add(self, model_id: str, version: str, model_object: Any) -> Dict[str, Any]:
        """Serializes, signs, and uploads a model object to the server."""
        model_bytes = pickle.dumps(model_object)
        
        if self._protector:
            logging.info("Protector: Transforming model for storage...")
            model_bytes = self._protector.protect_model(model_bytes)
        
        model_data_b64 = base64.b64encode(model_bytes).decode('utf-8')
        
        signature = generate_signature(signed_model_object(model_id, version, model_data_b64), self._client.signer)

        full_payload = {"model_data_b64": model_data_b64, "signature": signature}
        
        return self._client._make_request("post", f"/models/{model_id}/{version}", json=full_payload)

    def list(self) -> List[Dict[str, Any]]:
        """Lists all models and their versions available on the server."""
        return self._client._make_request("get", "/models")

    def _verify_and_decode(self, model_id: str, version: str, model_payload: Dict[str, Any]) -> Any:
        """
        Verifies the signature of a model payload (from the network or the
        disk cache) and deserializes it. Shared by both sources so a
        disk-cached model is held to the exact same trust check as a freshly
        downloaded one - it is never trusted just because it's local.
        """
        data_to_verify = signed_model_object(model_id, version, model_payload["model_data_b64"])
        signer_id = model_payload["signer_id"]

        # Look up the public key of the original signer in our trusted peer store.
        public_key = self._client.peer_public_keys.get(signer_id)
        if not public_key:
            raise APIError(status_code=409, detail=f"Cannot verify model signature. Public key for signer '{signer_id}' not found in local trust store.")

        is_valid = self._client.verify_signature(
            data=data_to_verify,
            signature_b64=model_payload["signature"],
            public_key=public_key
        )

        if not is_valid:
            raise APIError(status_code=409, detail="Downloaded model signature is invalid. The model may have been tampered with.")

        model_bytes = base64.b64decode(model_payload["model_data_b64"])
        return model_bytes if self._protector else pickle.loads(model_bytes)

    def _disk_cache_path(self, model_id: str, version: str) -> Path:
        safe_id = model_id.replace("/", "_")
        safe_version = version.replace("/", "_")
        return self._disk_cache_dir / f"{safe_id}__{safe_version}.json"

    def _read_disk_cache(self, model_id: str, version: str) -> Optional[Dict[str, Any]]:
        path = self._disk_cache_path(model_id, version)
        if not path.exists():
            return None
        try:
            with open(path) as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            logging.warning(f"Disk-cached model at {path} is unreadable, ignoring it: {e}")
            return None

    def _write_disk_cache(self, model_id: str, version: str, model_payload: Dict[str, Any]) -> None:
        # Owner-only permissions: when no protector is active this file holds
        # the actual pickled model bytes, same sensitivity as a private key.
        self._disk_cache_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self._disk_cache_dir, 0o700)
        fd = os.open(self._disk_cache_path(model_id, version), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(model_payload, f)

    def get(self, model_id: str, version: str) -> Optional[Any]:
        """
        Downloads, verifies, and deserializes a model from the server - or,
        if SMILE_MODEL_DISK_CACHE is on and a persisted copy exists, loads
        and re-verifies that instead, skipping the network entirely.

        Returns:
            The deserialized model object if found and verified, otherwise None.

        Raises:
            APIError: If the model's signature is invalid.
        """
        cache_key = (model_id, version)
        if self._cache_enabled and cache_key in self._cache:
            return ProtectedModel(
                self._cache[cache_key],
                model_id,
                version,
                self._client_checks,
                self._protector
            )

        if self._disk_cache_enabled:
            disk_payload = self._read_disk_cache(model_id, version)
            if disk_payload is not None:
                model_object = self._verify_and_decode(model_id, version, disk_payload)
                if self._cache_enabled:
                    self._cache[cache_key] = model_object
                logging.info(f"Loaded model '{model_id}:{version}' from disk cache (offline-capable).")
                return ProtectedModel(
                    model_object,
                    model_id,
                    version,
                    self._client_checks,
                    self._protector
                )

        try:
            model_payload = self._client._make_request("get", f"/models/{model_id}/{version}")
            model_object = self._verify_and_decode(model_id, version, model_payload)

            if self._cache_enabled:
                self._cache[cache_key] = model_object
            if self._disk_cache_enabled:
                self._write_disk_cache(model_id, version, model_payload)

            return ProtectedModel(
                model_object,
                model_id,
                version,
                self._client_checks,
                self._protector
            )
        except APIError as e:
            logging.error(f"Failed to get model: {e}")
            if e.status_code == 404:
                return None
            raise

    def delete(self, model_id: str, version: str) -> bool:
        """Deletes a model version from the server. Returns True on success."""
        try:
            self._client._make_request("delete", f"/models/{model_id}/{version}")
            self._cache.pop((model_id, version), None)
            if self._disk_cache_enabled:
                self._disk_cache_path(model_id, version).unlink(missing_ok=True)
            return True
        except APIError as e:
            if e.status_code == 404:
                return False
            raise

    def clear_cache(self) -> None:
        """Drops all cached model objects (in-memory only, not the disk cache)."""
        self._cache.clear()

    def clear_disk_cache(self) -> None:
        """Deletes all persisted models from the disk cache directory."""
        if self._disk_cache_dir.exists():
            for f in self._disk_cache_dir.glob("*.json"):
                f.unlink()