from typing import Any, Dict, List

from client.base import BaseClient
from client.api_error import APIError


class DataQuarantineClient:
    """
    Client for managing quarantined data points. Accessed via `SMILEClient.quarantine.data`.
    """
    def __init__(self, client: BaseClient):
        self._client = client
        self._base_url = "/quarantine/data"

    def list(self) -> List[Dict[str, Any]]:
        """
        Retrieves a list of all data items currently in quarantine (metadata only).

        Returns:
            A list of dictionaries, where each dictionary represents a quarantined data point.
        """
        return self._client._make_request("get", self._base_url)

    def get(self, item_id: str) -> Dict[str, Any]:
        """
        Retrieves the full details of a specific quarantined data point.

        Args:
            item_id: The unique identifier of the quarantined data point.

        Returns:
            A dictionary containing the details of the quarantined data point.
        """
        url = f"{self._base_url}/{item_id}"
        return self._client._make_request("get", url)

    def restore(self, item_id: str) -> Dict[str, Any]:
        """
        Restores a data item from quarantine to its target dataset.

        Args:
            item_id: The unique identifier of the data point to restore.

        Returns:
            A dictionary containing a confirmation message from the server.
        """
        url = f"{self._base_url}/{item_id}/unquarantine"
        return self._client._make_request("post", url)

    def delete(self, item_id: str) -> bool:
        """
        Permanently deletes a data point from quarantine.

        Args:
            item_id: The unique identifier of the data point to delete.

        Returns:
            True if deletion was successful.
        """
        url = f"{self._base_url}/{item_id}"
        try:
            self._client._make_request("delete", url)
            return True
        except APIError as e:
            if e.status_code == 404:
                return False
            raise


class ModelQuarantineClient:
    """
    Client for managing quarantined models. Accessed via `SMILEClient.quarantine.models`.
    """
    def __init__(self, client: BaseClient):
        self._client = client
        self._base_url = "/quarantine/models"

    def list(self) -> List[Dict[str, Any]]:
        """Retrieves a list of all models currently in quarantine (metadata only)."""
        return self._client._make_request("get", self._base_url)

    def get(self, item_id: str) -> Dict[str, Any]:
        """Retrieves the details of a specific quarantined model."""
        url = f"{self._base_url}/{item_id}"
        return self._client._make_request("get", url)

    def restore(self, item_id: str) -> Dict[str, Any]:
        """Restores a model from quarantine to the main model registry."""
        url = f"{self._base_url}/{item_id}/unquarantine"
        return self._client._make_request("post", url)

    def delete(self, item_id: str) -> bool:
        """Permanently deletes a model from quarantine."""
        url = f"{self._base_url}/{item_id}"
        try:
            self._client._make_request("delete", url)
            return True
        except APIError as e:
            if e.status_code == 404:
                return False
            raise


class QuarantineClient:
    """
    A client-side wrapper for interacting with the quarantine endpoints on the server.

    This class should not be instantiated directly. Use `SMILEClient.quarantine` to access
    the `data` and `models` sub-clients.
    """

    def __init__(self, client: BaseClient):
        """
        Initializes the QuarantineClient and its sub-clients.
        """
        self.data = DataQuarantineClient(client)
        self.models = ModelQuarantineClient(client)
