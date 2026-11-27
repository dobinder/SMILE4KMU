from typing import Any, Tuple, Dict
from abc import ABC, abstractmethod

class QualityCheck(ABC):
    """Base interface for all quality checks."""

    def start(self):
        """
        Called when the application starts.
        Override to initialize resources (e.g., load data from disk).
        """
        pass

    def stop(self):
        """
        Called when the application shuts down.
        Override to clean up resources.
        """
        pass

    @abstractmethod
    def check(self, item: Any) -> Tuple[bool, str]:
        """
        Performs a quality check on the given item.

        Args:
            item: The item to check (e.g., a data point dictionary, model bytes).

        Returns:
            A tuple: (True if check passes, False otherwise, reason_string).
        """
        pass

    @property
    @abstractmethod
    def name(self) -> str:
        """Returns the unique name of the check."""
        pass

class DataQualityCheck(QualityCheck):
    """Interface for data point quality checks."""
    @abstractmethod
    def check(self, data_point: Dict[str, Any]) -> Tuple[bool, str]:
        """
        Performs a quality check on a data point.

        Args:
            data_point: The data point as a dictionary.

        Returns:
            A tuple: (True if check passes, False otherwise, reason_string).
        """
        pass

class ModelQualityCheck(QualityCheck):
    """Interface for model quality checks."""
    @abstractmethod
    def check(self, model_bytes: bytes) -> Tuple[bool, str]:
        """
        Performs a quality check on model bytes.

        Args:
            model_bytes: The raw bytes of the model.

        Returns:
            A tuple: (True if check passes, False otherwise, reason_string).
        """
        pass
