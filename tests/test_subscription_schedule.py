import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

from routerforge.errors import StageError
from routerforge.maintenance import Session
from routerforge.settings import Settings


class SubscriptionScheduleTests(unittest.TestCase):
    def setUp(self):
        self.session = Session(Settings(), Mock())
        self.session.backend = SimpleNamespace(name="forkop")
        self.session.tr = Mock()
        self.session.change = Mock(side_effect=lambda reason: nullcontext())
        self.session._apply_checked = Mock()

    def test_schedule(self):
        self.session.tr.run.return_value = (0, "RF_SCHEDULE:2")
        self.assertEqual(self.session.set_subscription_schedule("3h"), 2)
        script = self.session.tr.run.call_args.args[0]
        self.assertIn("subscription_update_interval=3h", script)
        self.assertIn("subscription_update_enabled=1", script)
        self.assertIn("http://*|https://*", script)
        self.session.change.assert_called_once_with("subscription-schedule")
        self.session._apply_checked.assert_called_once()

    def test_invalid_interval(self):
        with self.assertRaises(ValueError):
            self.session.set_subscription_schedule("invalid")
        self.session.tr.run.assert_not_called()
        self.session.change.assert_not_called()

    def test_other_backend(self):
        self.session.backend.name = "podkop"
        with self.assertRaises(StageError):
            self.session.set_subscription_schedule("1h")
        self.session.tr.run.assert_not_called()

    def test_failed_write(self):
        self.session.tr.run.return_value = (4, "")
        with self.assertRaises(StageError):
            self.session.set_subscription_schedule("1h")
        self.session._apply_checked.assert_not_called()

    def test_missing_confirmation(self):
        self.session.tr.run.return_value = (0, "")
        with self.assertRaises(StageError):
            self.session.set_subscription_schedule("1h")
        self.session._apply_checked.assert_not_called()


if __name__ == "__main__":
    unittest.main()
