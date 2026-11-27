import base64
import os
import pickle
import unittest

from client.api_error import APIError
from client.models import ModelAPI


class FakeBaseClient:
    """Stands in for BaseClient so these tests don't need a live server or certs."""

    def __init__(self, model_object):
        self.calls = []
        self.peer_public_keys = {"test-signer": "fake-public-key"}
        self._model_bytes = pickle.dumps(model_object)

    def _make_request(self, method, endpoint, **kwargs):
        self.calls.append((method, endpoint))
        if method == "get":
            return {
                "model_data_b64": base64.b64encode(self._model_bytes).decode("utf-8"),
                "signer_id": "test-signer",
                "signature": "unused",
            }
        return None

    def verify_signature(self, data, signature_b64, public_key) -> bool:
        return True


class NotFoundBaseClient(FakeBaseClient):
    def _make_request(self, method, endpoint, **kwargs):
        self.calls.append((method, endpoint))
        if method == "get":
            raise APIError(status_code=404, detail="not found")
        return None


class MockModel:
    def __init__(self, factor=2):
        self.factor = factor


class TestModelCache(unittest.TestCase):
    def setUp(self):
        os.environ.pop("SMILE_MODEL_CACHE", None)

    def tearDown(self):
        os.environ.pop("SMILE_MODEL_CACHE", None)

    def test_cache_disabled_by_default_hits_network_every_time(self):
        fake_client = FakeBaseClient(MockModel())
        api = ModelAPI(fake_client, client_checks=[])

        api.get("model-a", "1.0")
        api.get("model-a", "1.0")

        get_calls = [c for c in fake_client.calls if c[0] == "get"]
        self.assertEqual(len(get_calls), 2)

    def test_cache_enabled_hits_network_once(self):
        os.environ["SMILE_MODEL_CACHE"] = "true"
        fake_client = FakeBaseClient(MockModel())
        api = ModelAPI(fake_client, client_checks=[])

        first = api.get("model-a", "1.0")
        second = api.get("model-a", "1.0")

        get_calls = [c for c in fake_client.calls if c[0] == "get"]
        self.assertEqual(len(get_calls), 1)
        # Same underlying object served from cache both times.
        self.assertIs(first._model_object, second._model_object)

    def test_404_is_never_cached(self):
        os.environ["SMILE_MODEL_CACHE"] = "true"
        fake_client = NotFoundBaseClient(MockModel())
        api = ModelAPI(fake_client, client_checks=[])

        self.assertIsNone(api.get("missing", "1.0"))
        self.assertIsNone(api.get("missing", "1.0"))

        get_calls = [c for c in fake_client.calls if c[0] == "get"]
        self.assertEqual(len(get_calls), 2)

    def test_delete_invalidates_cache_entry(self):
        os.environ["SMILE_MODEL_CACHE"] = "true"
        fake_client = FakeBaseClient(MockModel())
        api = ModelAPI(fake_client, client_checks=[])

        api.get("model-a", "1.0")
        api.delete("model-a", "1.0")
        api.get("model-a", "1.0")

        get_calls = [c for c in fake_client.calls if c[0] == "get"]
        self.assertEqual(len(get_calls), 2)

    def test_clear_cache(self):
        os.environ["SMILE_MODEL_CACHE"] = "true"
        fake_client = FakeBaseClient(MockModel())
        api = ModelAPI(fake_client, client_checks=[])

        api.get("model-a", "1.0")
        api.clear_cache()
        api.get("model-a", "1.0")

        get_calls = [c for c in fake_client.calls if c[0] == "get"]
        self.assertEqual(len(get_calls), 2)


if __name__ == "__main__":
    unittest.main()
