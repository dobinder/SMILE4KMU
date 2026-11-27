import os
import unittest

from client import config


class TestClientConfig(unittest.TestCase):
    def setUp(self):
        for name in ("SMILE_MODEL_CACHE", "SMILE_PROTECTOR_ENABLED", "SMILE_ENABLED_CLIENT_CHECKS"):
            os.environ.pop(name, None)

    tearDown = setUp

    def test_model_cache_defaults_off(self):
        self.assertFalse(config.get_model_cache_enabled())

    def test_model_cache_true_values(self):
        for value in ("true", "True", "1", "yes", "YES"):
            os.environ["SMILE_MODEL_CACHE"] = value
            self.assertTrue(config.get_model_cache_enabled(), msg=value)

    def test_model_cache_false_values(self):
        for value in ("false", "0", "no", "garbage"):
            os.environ["SMILE_MODEL_CACHE"] = value
            self.assertFalse(config.get_model_cache_enabled(), msg=value)

    def test_protector_enabled_defaults_on(self):
        self.assertTrue(config.get_protector_enabled())

    def test_protector_enabled_can_be_turned_off(self):
        os.environ["SMILE_PROTECTOR_ENABLED"] = "false"
        self.assertFalse(config.get_protector_enabled())

    def test_enabled_client_checks_unset_means_none(self):
        self.assertIsNone(config.get_enabled_client_checks())

    def test_enabled_client_checks_parses_comma_list(self):
        os.environ["SMILE_ENABLED_CLIENT_CHECKS"] = "CheckA, CheckB,CheckC"
        self.assertEqual(config.get_enabled_client_checks(), ["CheckA", "CheckB", "CheckC"])


if __name__ == "__main__":
    unittest.main()
