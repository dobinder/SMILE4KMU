from __future__ import annotations
from typing import Tuple

class ClientSideCheck:
    """Base class for all client-side checks."""

    @property
    def name(self) -> str:
        """Returns the unique name of the check."""
        raise NotImplementedError

    def start(self):
        """
        Called when the client context starts.
        Override to initialize resources (e.g., load data from disk).
        """
        pass

    def stop(self):
        """
        Called when the client context exits.
        Override to clean up resources.
        """
        raise NotImplementedError

    def check(self, *args, **kwargs) -> Tuple[bool, str]:
        """
        Performs a check on the input arguments for a model method call.

        Args:
            *args: Positional arguments passed to the model method.
            **kwargs: Keyword arguments passed to the model method.

        Returns:
            A tuple: (True if check passes, False otherwise, reason_string).
        """
        raise NotImplementedError