import unittest

from shared.model_protection import ModelProtection
from shared.loader import filter_named, select_named


class Item:
    def __init__(self, name):
        self.name = name


class TestFilterNamed(unittest.TestCase):
    def test_none_keeps_everything(self):
        items = [Item("A"), Item("B")]
        self.assertEqual(filter_named(items, None, "SOME_ENV_VAR"), items)

    def test_filters_to_named_subset(self):
        items = [Item("A"), Item("B"), Item("C")]
        result = filter_named(items, ["B", "C"], "SOME_ENV_VAR")
        self.assertEqual([i.name for i in result], ["B", "C"])

    def test_unknown_name_is_ignored_not_raised(self):
        items = [Item("A")]
        result = filter_named(items, ["A", "DoesNotExist"], "SOME_ENV_VAR")
        self.assertEqual([i.name for i in result], ["A"])

    def test_empty_list_disables_everything(self):
        items = [Item("A"), Item("B")]
        self.assertEqual(filter_named(items, [], "SOME_ENV_VAR"), [])


if __name__ == "__main__":
    unittest.main()


class TestSelectNamed(unittest.TestCase):
    """select_named() decides which single protector is active. An arbitrary
    pick would make directory order a security decision, so ambiguity raises."""

    class _Item:
        def __init__(self, name): self._name = name
        @property
        def name(self): return self._name

    def setUp(self):
        self.a = self._Item("Alpha")
        self.b = self._Item("Beta")

    def test_none_discovered_returns_none(self):
        self.assertIsNone(select_named([], None, "VAR"))

    def test_single_discovered_is_used_without_config(self):
        self.assertIs(select_named([self.a], None, "VAR"), self.a)

    def test_ambiguous_without_request_raises(self):
        with self.assertRaises(RuntimeError) as ctx:
            select_named([self.a, self.b], None, "VAR")
        self.assertIn("VAR", str(ctx.exception))

    def test_request_picks_the_named_one(self):
        self.assertIs(select_named([self.a, self.b], "Beta", "VAR"), self.b)

    def test_unknown_request_raises_and_lists_what_exists(self):
        with self.assertRaises(RuntimeError) as ctx:
            select_named([self.a, self.b], "Missing", "VAR")
        self.assertIn("Alpha", str(ctx.exception))

    def test_request_with_nothing_discovered_raises(self):
        with self.assertRaises(RuntimeError):
            select_named([], "Alpha", "VAR")


class TestProtectorDefaultName(unittest.TestCase):
    def test_name_defaults_to_class_name(self):
        class MyProtector(ModelProtection):
            def protect_model(self, b): return b
            def run_secure_model_check(self, b, f): return f(b)
        self.assertEqual(MyProtector().name, "MyProtector")

    def test_name_can_be_overridden(self):
        class Renamed(ModelProtection):
            @property
            def name(self): return "custom-handle"
            def protect_model(self, b): return b
            def run_secure_model_check(self, b, f): return f(b)
        self.assertEqual(Renamed().name, "custom-handle")
