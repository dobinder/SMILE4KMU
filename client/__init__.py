import os
import logging
from pathlib import Path
from typing import List

from client.quarantine import QuarantineClient

from client.base import BaseClient
from client.checks.base import ClientSideCheck
from client.config import get_protector_enabled, get_protector_name, get_enabled_client_checks, get_decrypt_once_enabled
from shared.loader import load_extensions, filter_named, select_named
from client.data import DataAPI
from client.models import ModelAPI
from client.api_error import APIError
from shared.model_protection import ModelProtection

logging.basicConfig(
    level=os.environ.get('LOGLEVEL', 'INFO').upper()
)


class SMILEClient(object):

    def __init__(self, identity_name: str, crypto_dir: str, base_url: str = "https://localhost:8000"):
        """
        Args:
            identity_name: The common name of the client identity (e.g., 'data_writer_1' ;
                        same as defined in crypto_setup/config.yaml).
            crypto_dir: The path to the directory containing all certificates and keys.
                        This directory is expected to contain 'ca.pem' and files like
                        '{identity_name}.pem' and '{identity_name}.key'.
            base_url: The base URL of the SMILE server.
        """
        crypto_path = Path(crypto_dir)
        cert_path = str(crypto_path / f"{identity_name}.pem")
        key_path = str(crypto_path / f"{identity_name}.key")
        ca_path = str(crypto_path / "ca.pem")

        self._base_client = BaseClient(cert_path, key_path, ca_path, crypto_dir, base_url)
        self._client_checks: List[ClientSideCheck] = load_extensions(
            "client.checks.model_input_checks", ClientSideCheck
        )

        self._client_checks = filter_named(
            self._client_checks, get_enabled_client_checks(), "SMILE_ENABLED_CLIENT_CHECKS"
        )
        logging.info(f"Active client-side checks: {[check.name for check in self._client_checks]}")

        for check in self._client_checks:
            try:
                check.start()
            except Exception as e:
                logging.error(f"Error starting client-side check '{check.name}': {e}", exc_info=True)

        # 2. Load Model Protection (Enforce 0 or 1 protector)
        # SMILE_PROTECTOR_ENABLED is the master switch and wins outright: when
        # it is off, a leftover SMILE_PROTECTOR name is ignored, not an error.
        if get_protector_enabled():
            protectors = load_extensions("shared.model_protector", ModelProtection)
            self._protector = select_named(protectors, get_protector_name(), "SMILE_PROTECTOR")
        else:
            self._protector = None

        if self._protector:
            self._protector.start()
            self._protector.bind_identity(crypto_path, identity_name)
            logging.info(f"Model Protection active: {self._protector.__class__.__name__}")
            if get_decrypt_once_enabled():
                self._protector.configure(decrypt_once=True)
                logging.info("Model Protection: decrypt-once mode enabled.")
        else:
            logging.info(f"Model Protection inactive")
        
        self.data = DataAPI(self._base_client)
        self.models = ModelAPI(self._base_client, self._client_checks, self._protector)
        self.quarantine = QuarantineClient(self._base_client)

    def __enter__(self):
        """Enter the runtime context related to this object."""
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        """Exit the runtime context and clean up resources."""
        logging.info("SMILEClient context exiting. Stopping all client-side checks.")
        for check in self._client_checks:
            try:
                check.stop()
            except Exception as e:
                logging.error(f"Error stopping client-side check '{check.name}': {e}", exc_info=True)

        if self._protector:
            try:
                self._protector.stop()
                logging.info("Model protector stopped.")
            except Exception as e:
                logging.error(f"Error stopping protector: {e}")    