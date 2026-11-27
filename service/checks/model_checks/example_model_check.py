import logging
from typing import Tuple
from ..base import ModelQualityCheck

class ExampleModelCheck(ModelQualityCheck):

    @property
    def name(self) -> str:
        return "ExampleModelCheck"

    def start(self):
        """Logs a message when the service starts."""
        logging.info(f"[{self.name}] Starting up the model check.")

    def stop(self):
        """Logs a message when the service stops."""
        logging.info(f"[{self.name}] Stopping the model check.")

    def check(self, model_bytes: bytes) -> Tuple[bool, str]:
        # Perform model check here
        # return False, "Error Message" if the check didn't pass

        return True, "Model check passed."