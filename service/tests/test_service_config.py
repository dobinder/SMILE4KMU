import os
import unittest

from service import config


class TestServiceConfig(unittest.TestCase):
    def setUp(self):
        for name in ("SMILE_PROTECTOR_ENABLED", "SMILE_ENABLED_MODEL_CHECKS", "SMILE_ENABLED_DATA_CHECKS"):
            os.environ.pop(name, None)

    tearDown = setUp

    def test_protector_enabled_defaults_on(self):
        self.assertTrue(config.get_protector_enabled())

    def test_protector_enabled_can_be_turned_off(self):
        os.environ["SMILE_PROTECTOR_ENABLED"] = "false"
        self.assertFalse(config.get_protector_enabled())

    def test_enabled_model_checks_unset_means_none(self):
        self.assertIsNone(config.get_enabled_model_checks())

    def test_enabled_model_checks_parses_comma_list(self):
        os.environ["SMILE_ENABLED_MODEL_CHECKS"] = "PickleScanCheck"
        self.assertEqual(config.get_enabled_model_checks(), ["PickleScanCheck"])

    def test_enabled_data_checks_unset_means_none(self):
        self.assertIsNone(config.get_enabled_data_checks())

    def test_enabled_data_checks_parses_comma_list(self):
        os.environ["SMILE_ENABLED_DATA_CHECKS"] = "ExampleOutlierCheck, AnotherCheck"
        self.assertEqual(config.get_enabled_data_checks(), ["ExampleOutlierCheck", "AnotherCheck"])


if __name__ == "__main__":
    unittest.main()
