"""
Protector selection with more than one protector present on disk.

This is the case that made shared/model_protector/deactivated/ necessary: two
protectors could not coexist, so one had to be physically moved out of the way.
With SMILE_PROTECTOR they can live side by side and the active one is chosen
per deployment instead of per checkout.

A second protector is written into shared/model_protector/ for the duration of
these tests and removed afterwards.
"""

import os
import unittest
import importlib
from pathlib import Path

from client import SMILEClient

PROJECT_ROOT = Path(__file__).parent.parent.parent
CRYPTO_DIR = PROJECT_ROOT / "crypto_setup"
PROTECTOR_DIR = PROJECT_ROOT / "shared" / "model_protector"
SECOND = PROTECTOR_DIR / "_selection_test_protector.py"

# data_writer_1 has generated certs in this repo and is only used to construct a
# client - no network call is made, so no live server is needed.
IDENTITY_NAME = "data_writer_1"

SECOND_SOURCE = '''from shared.model_protection import ModelProtection


class SelectionTestProtector(ModelProtection):
    def protect_model(self, model_bytes: bytes) -> bytes:
        return model_bytes

    def run_secure_model_check(self, protected_bytes, check_func):
        return check_func(protected_bytes)
'''

ENV_VARS = ("SMILE_PROTECTOR", "SMILE_PROTECTOR_ENABLED")


class TestProtectorSelection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        SECOND.write_text(SECOND_SOURCE)

    @classmethod
    def tearDownClass(cls):
        # Order matters: drop the extra protector and the env overrides BEFORE
        # the final reload, so service.main is left in the same state the rest
        # of the suite expects. Reloading it is what makes these tests exercise
        # the real module, but it mutates global state other tests then inherit.
        SECOND.unlink(missing_ok=True)
        for name in ENV_VARS:
            os.environ.pop(name, None)
        # Restore the suite-wide default from conftest.py (protection disabled)
        # instead of leaving a protector selected.
        os.environ.pop("SMILE_PROTECTOR", None)
        os.environ["SMILE_PROTECTOR_ENABLED"] = "false"
        import service.main
        importlib.reload(service.main)

    def setUp(self):
        for name in ENV_VARS:
            os.environ.pop(name, None)

    tearDown = setUp

    def _client(self) -> SMILEClient:
        return SMILEClient(identity_name=IDENTITY_NAME, crypto_dir=str(CRYPTO_DIR / "certs"))

    def _service_protector(self):
        """Re-import the service module so it re-reads the env vars."""
        import service.main
        return importlib.reload(service.main).model_protector

    # --- discovery ------------------------------------------------------
    def test_both_protectors_are_discovered(self):
        from shared.loader import load_extensions
        from shared.model_protection import ModelProtection
        names = {p.name for p in load_extensions("shared.model_protector", ModelProtection)}
        self.assertIn("HybridKemProtector", names)
        self.assertIn("SelectionTestProtector", names)

    # --- ambiguity must not be resolved silently ------------------------
    def test_client_refuses_when_ambiguous(self):
        with self.assertRaises(RuntimeError):
            self._client()

    def test_service_refuses_when_ambiguous(self):
        with self.assertRaises(RuntimeError):
            self._service_protector()

    # --- explicit selection, both sides ---------------------------------
    def test_client_selects_requested_protector(self):
        os.environ["SMILE_PROTECTOR"] = "SelectionTestProtector"
        self.assertEqual(self._client()._protector.name, "SelectionTestProtector")

    def test_service_selects_requested_protector(self):
        os.environ["SMILE_PROTECTOR"] = "SelectionTestProtector"
        self.assertEqual(self._service_protector().name, "SelectionTestProtector")

    def test_client_and_service_agree_on_the_same_name(self):
        os.environ["SMILE_PROTECTOR"] = "HybridKemProtector"
        self.assertEqual(self._client()._protector.name, self._service_protector().name)

    # --- unknown name fails loudly rather than falling back -------------
    def test_unknown_name_raises_on_client(self):
        os.environ["SMILE_PROTECTOR"] = "NoSuchProtector"
        with self.assertRaises(RuntimeError):
            self._client()

    # --- the master switch wins over a stale name -----------------------
    def test_disabled_ignores_a_leftover_protector_name(self):
        os.environ["SMILE_PROTECTOR_ENABLED"] = "false"
        os.environ["SMILE_PROTECTOR"] = "SelectionTestProtector"
        self.assertIsNone(self._client()._protector)
        self.assertIsNone(self._service_protector())

    def test_disabled_ignores_an_unknown_protector_name(self):
        os.environ["SMILE_PROTECTOR_ENABLED"] = "false"
        os.environ["SMILE_PROTECTOR"] = "NoSuchProtector"
        self.assertIsNone(self._client()._protector)
        self.assertIsNone(self._service_protector())


if __name__ == "__main__":
    unittest.main()
