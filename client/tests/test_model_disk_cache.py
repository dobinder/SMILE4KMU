import json
import os
import stat
import tempfile
import unittest

from client.api_error import APIError
from client.models import ModelAPI
from client.tests.test_model_cache import FakeBaseClient, MockModel


class RejectingBaseClient(FakeBaseClient):
    """Signature verification always fails - simulates a tampered payload."""

    def verify_signature(self, data, signature_b64, public_key) -> bool:
        return False


class TestModelDiskCache(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["SMILE_MODEL_DISK_CACHE_DIR"] = self._tmpdir.name
        os.environ.pop("SMILE_MODEL_DISK_CACHE", None)
        os.environ.pop("SMILE_MODEL_CACHE", None)

    def tearDown(self):
        os.environ.pop("SMILE_MODEL_DISK_CACHE", None)
        os.environ.pop("SMILE_MODEL_DISK_CACHE_DIR", None)
        os.environ.pop("SMILE_MODEL_CACHE", None)
        self._tmpdir.cleanup()

    def test_disabled_by_default_writes_nothing(self):
        fake_client = FakeBaseClient(MockModel())
        api = ModelAPI(fake_client, client_checks=[])

        api.get("model-a", "1.0")

        self.assertEqual(list(os.listdir(self._tmpdir.name)), [])

    def test_persists_and_survives_a_fresh_process(self):
        os.environ["SMILE_MODEL_DISK_CACHE"] = "true"
        fake_client = FakeBaseClient(MockModel(factor=7))
        api = ModelAPI(fake_client, client_checks=[])
        api.get("model-a", "1.0")
        self.assertEqual(len([c for c in fake_client.calls if c[0] == "get"]), 1)

        # Simulate a fresh process: new ModelAPI, new fake client (no network
        # calls should ever reach it), same disk cache dir.
        fresh_client = FakeBaseClient(MockModel(factor=999))
        fresh_api = ModelAPI(fresh_client, client_checks=[])
        model = fresh_api.get("model-a", "1.0")

        self.assertEqual([c for c in fresh_client.calls if c[0] == "get"], [])
        self.assertEqual(model._model_object.factor, 7)  # from disk, not the fresh client

    def test_tampered_disk_cache_raises_not_silently_trusted(self):
        os.environ["SMILE_MODEL_DISK_CACHE"] = "true"
        fake_client = FakeBaseClient(MockModel())
        api = ModelAPI(fake_client, client_checks=[])
        api.get("model-a", "1.0")

        rejecting_client = RejectingBaseClient(MockModel())
        rejecting_api = ModelAPI(rejecting_client, client_checks=[])

        with self.assertRaises(APIError):
            rejecting_api.get("model-a", "1.0")

    def test_corrupted_cache_file_falls_back_to_network(self):
        os.environ["SMILE_MODEL_DISK_CACHE"] = "true"
        fake_client = FakeBaseClient(MockModel())
        api = ModelAPI(fake_client, client_checks=[])

        cache_path = api._disk_cache_path("model-a", "1.0")
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text("not valid json{{{")

        model = api.get("model-a", "1.0")

        self.assertIsNotNone(model)
        self.assertEqual(len([c for c in fake_client.calls if c[0] == "get"]), 1)

    def test_delete_removes_disk_cache_file(self):
        os.environ["SMILE_MODEL_DISK_CACHE"] = "true"
        fake_client = FakeBaseClient(MockModel())
        api = ModelAPI(fake_client, client_checks=[])
        api.get("model-a", "1.0")
        self.assertTrue(api._disk_cache_path("model-a", "1.0").exists())

        api.delete("model-a", "1.0")

        self.assertFalse(api._disk_cache_path("model-a", "1.0").exists())

    def test_written_payload_matches_server_shape(self):
        os.environ["SMILE_MODEL_DISK_CACHE"] = "true"
        fake_client = FakeBaseClient(MockModel())
        api = ModelAPI(fake_client, client_checks=[])
        api.get("model-a", "1.0")

        with open(api._disk_cache_path("model-a", "1.0")) as f:
            payload = json.load(f)

        self.assertEqual(set(payload.keys()), {"model_data_b64", "signer_id", "signature"})

    def test_cache_dir_and_file_are_owner_only(self):
        os.environ["SMILE_MODEL_DISK_CACHE"] = "true"
        fake_client = FakeBaseClient(MockModel())
        api = ModelAPI(fake_client, client_checks=[])
        api.get("model-a", "1.0")

        dir_mode = stat.S_IMODE(os.stat(self._tmpdir.name).st_mode)
        file_mode = stat.S_IMODE(os.stat(api._disk_cache_path("model-a", "1.0")).st_mode)
        self.assertEqual(dir_mode, 0o700)
        self.assertEqual(file_mode, 0o600)

    def test_clear_disk_cache(self):
        os.environ["SMILE_MODEL_DISK_CACHE"] = "true"
        fake_client = FakeBaseClient(MockModel())
        api = ModelAPI(fake_client, client_checks=[])
        api.get("model-a", "1.0")
        self.assertTrue(api._disk_cache_path("model-a", "1.0").exists())

        api.clear_disk_cache()

        self.assertFalse(api._disk_cache_path("model-a", "1.0").exists())


if __name__ == "__main__":
    unittest.main()
