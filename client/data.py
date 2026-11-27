import pandas as pd
from typing import Dict, Any, List, Optional

from client.base import BaseClient, generate_signature
from shared.pqcrypto import signed_data_object
from client.api_error import APIError


class DatasetClient:
    """
    A client-side wrapper for interacting with a single dataset on the server.
    This class should not be instantiated directly. Use `SMILEClient.data.get()` instead.
    """
    def __init__(self, dataset_name: str, client: BaseClient):
        self._name = dataset_name
        self._client = client

    def add_datapoint(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Adds a single data point to the dataset."""
        signature = generate_signature(signed_data_object(self._name, data), self._client.signer)
        payload = {"data": data, "signature": signature}
        return self._client._make_request("post", f"/datasets/{self._name}/data", json=payload)

    def add_datapoint_batch(self, data_list: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Adds a batch of data points to the dataset."""
        items = [
            {"data": data, "signature": generate_signature(signed_data_object(self._name, data), self._client.signer)}
            for data in data_list
        ]
        payload = {"items": items}
        return self._client._make_request("post", f"/datasets/{self._name}/data/batch", json=payload)

    def get_data(self, skip: int = 0, limit: int = 100, fetch_all: bool = False, include_metadata: bool = False, verify_signatures: bool = True) -> pd.DataFrame:
        """Retrieves data from the dataset and returns it as a pandas DataFrame."""
        # If verification is on, we must fetch metadata.
        should_fetch_metadata = include_metadata or verify_signatures

        def _fetch_page(current_skip, page_limit):
            params = {"skip": current_skip, "limit": page_limit, "include_metadata": should_fetch_metadata}
            return self._client._make_request("get", f"/datasets/{self._name}/data", params=params)

        if fetch_all:
            all_data = []
            current_skip = 0
            page_limit = 1000
            while True:
                page_data = _fetch_page(current_skip, page_limit)
                if not page_data:
                    break
                all_data.extend(page_data)
                current_skip += len(page_data)
                if len(page_data) < page_limit:
                    break
            raw_data = all_data
        else:
            raw_data = _fetch_page(skip, limit)

        if verify_signatures and raw_data:
            for row in raw_data:
                self._verify_row(row)

        # If the user didn't explicitly ask for metadata, remove it before returning.
        if not include_metadata and raw_data:
            for row in raw_data:
                row.pop("id", None)
                row.pop("signature", None)
                row.pop("signer_id", None)
                row.pop("created_at", None)

        return pd.DataFrame(raw_data)

    def get_datapoint(self, point_id: int, verify_signatures: bool = True) -> Optional[Dict[str, Any]]:
        """Retrieves a single data point by its ID."""
        try:
            data_point = self._client._make_request("get", f"/datasets/{self._name}/data/{point_id}")
            if data_point and verify_signatures:
                self._verify_row(data_point)
            return data_point
        except APIError as e:
            if e.status_code == 404:
                return None
            raise

    def _verify_row(self, row: Dict[str, Any]):
        """Verifies the signature of a single data row."""
        data_to_verify = row.copy()
        signer_id = data_to_verify.pop("signer_id")
        signature = data_to_verify.pop("signature")
        data_to_verify.pop("id", None)
        data_to_verify.pop("created_at", None)

        public_key = self._client.peer_public_keys.get(signer_id)
        if not public_key:
            raise APIError(status_code=409, detail=f"Cannot verify data point. Public key for signer '{signer_id}' not found.")

        if not self._client.verify_signature(signed_data_object(self._name, data_to_verify), signature, public_key):
            raise APIError(status_code=409, detail=f"Signature verification failed for data point ID {row.get('id')}. Data may be compromised.")

    def update_datapoint(self, point_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
        """Updates a data point by its ID."""
        signature = generate_signature(signed_data_object(self._name, data), self._client.signer)
        payload = {"data": data, "signature": signature}
        return self._client._make_request("put", f"/datasets/{self._name}/data/{point_id}", json=payload)

    def delete_datapoint(self, point_id: int) -> bool:
        """Deletes a data point by its ID. Returns True on success."""
        try:
            self._client._make_request("delete", f"/datasets/{self._name}/data/{point_id}")
            return True
        except APIError as e:
            if e.status_code == 404:
                return False
            raise


class DataAPI:
    """Handles all dataset-related API interactions."""
    def __init__(self, client: BaseClient):
        self._client = client

    def create(self, name: str, columns: List[Dict[str, str]]) -> Dict[str, Any]:
        """Creates a new dataset on the server."""
        payload = {"name": name, "columns": columns}
        return self._client._make_request("post", "/datasets", json=payload)

    def get(self, dataset_name: str) -> Optional[DatasetClient]:
        """Retrieves a wrapper object for a dataset."""
        try:
            self._client._make_request("get", f"/datasets/{dataset_name}")
            return DatasetClient(dataset_name, self._client)
        except APIError as e:
            if e.status_code == 404:
                return None
            raise

    def list(self) -> List[Dict[str, Any]]:
        """Lists all available datasets on the server."""
        return self._client._make_request("get", "/datasets")

    def delete(self, dataset_name: str) -> bool:
        """Deletes an entire dataset and all its data. Returns True on success."""
        try:
            self._client._make_request("delete", f"/datasets/{dataset_name}")
            return True
        except APIError as e:
            if e.status_code == 404:
                return False
            raise