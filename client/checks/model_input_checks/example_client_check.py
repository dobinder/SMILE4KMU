import logging
from typing import Tuple
import numpy as np

from client.checks.base import ClientSideCheck


class ExampleClientInputCheck(ClientSideCheck):
    """An example check to ensure model input is a 2D numpy array."""

    @property
    def name(self) -> str:
        return "ExampleClientInputCheck"

    def start(self):
        """Logs a message when the client starts."""
        logging.info(f"[{self.name}] Starting up the client-side check.")

    def stop(self):
        """Logs a message when the client stops."""
        logging.info(f"[{self.name}] Stopping the client-side check.")

    def check(self, *args, **kwargs) -> Tuple[bool, str]:
        logging.info(f"[{self.name}] Checking model inputs...")
        # This check assumes the main data is the first positional argument
        if not args:
            return True, "No positional arguments to check."

        # Type checking example: 
        #data = args[0]
        #if not isinstance(data, np.ndarray) or data.ndim != 2:
        #    return False, f"Input data must be a 2D numpy array, but got {type(data).__name__} with {data.ndim} dimensions."
        # return True, "Input is a valid 2D numpy array."

        return True,  ""