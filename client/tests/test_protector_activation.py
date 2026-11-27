import os
import unittest
from pathlib import Path

from client import SMILEClient

PROJECT_ROOT = Path(__file__).parent.parent.parent
CRYPTO_DIR = PROJECT_ROOT / "crypto_setup"
# data_writer_1 has generated certs in this repo and is only used here to
# construct a client - no network call is made, so no live server is needed.
IDENTITY_NAME = "data_writer_1"


class TestProtectorActivation(unittest.TestCase):
    def setUp(self):
        for name in ("SMILE_PROTECTOR", "SMILE_PROTECTOR_ENABLED", "SMILE_ENABLED_CLIENT_CHECKS"):
            os.environ.pop(name, None)

    tearDown = setUp

    def _make_client(self) -> SMILEClient:
        return SMILEClient(identity_name=IDENTITY_NAME, crypto_dir=str(CRYPTO_DIR / "certs"))

    def test_protector_loads_when_selected(self):
        os.environ["SMILE_PROTECTOR"] = "HybridKemProtector"
        client = self._make_client()
        # There is no default protector anymore; naming one activates it.
        self.assertIsNotNone(client._protector)
        self.assertEqual(client._protector.name, "HybridKemProtector")

    def test_protector_disabled_via_env(self):
        os.environ["SMILE_PROTECTOR_ENABLED"] = "false"
        client = self._make_client()
        self.assertIsNone(client._protector)

    def test_enabled_client_checks_filters_by_name(self):
        os.environ["SMILE_ENABLED_CLIENT_CHECKS"] = "DoesNotExist"
        client = self._make_client()
        self.assertEqual(client._client_checks, [])

    def test_enabled_client_checks_unset_keeps_all(self):
        client = self._make_client()
        names = {check.name for check in client._client_checks}
        self.assertIn("ExampleClientInputCheck", names)


if __name__ == "__main__":
    unittest.main()
