import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call

from routerforge.errors import StageError
from routerforge.maintenance import Session
from routerforge.settings import Settings


class ProviderRefreshTests(unittest.TestCase):
    def setUp(self):
        self.session = Session(Settings(), Mock())
        self.session.backend = SimpleNamespace(name="forkop")
        self.session.clash_request = Mock()
        self.session.tr = Mock()
        self.session.tr.run.return_value = (1, "")

    def test_remote_only_and_partial_failure(self):
        self.session.clash_request.side_effect = [
            {"providers": {
                "A / B": {"vehicleType": "HTTP"},
                "local": {"vehicleType": "File"},
                "bad": {"vehicleType": "HTTP"},
                "last": {"vehicleType": "Remote"},
                "new-local": {"vehicleType": "Local"},
                "unknown": {"vehicleType": "Other"},
            }},
            {}, StageError("Unavailable"), {},
        ]
        result = self.session.update_subscriptions()
        self.assertEqual((result["updated"], result["failed"]), (2, 1))
        self.assertEqual(self.session.clash_request.call_args_list, [
            call("GET", "/providers/proxies"),
            call("PUT", "/providers/proxies/A%20%2F%20B"),
            call("PUT", "/providers/proxies/bad"),
            call("PUT", "/providers/proxies/last"),
        ])

    def test_configured_remote_missing_from_runtime_is_attempted_once(self):
        self.session.tr.run.return_value = (0, "Test Section/backup\nTest Section/backup\n")
        self.session.clash_request.side_effect = [{"providers": {}}, {}]
        result = self.session.update_subscriptions()
        self.assertEqual((result["updated"], result["failed"]), (1, 0))
        self.assertEqual(self.session.clash_request.call_args_list, [
            call("GET", "/providers/proxies"),
            call("PUT", "/providers/proxies/Test%20Section%2Fbackup"),
        ])

    def test_absent_runtime_provider_failure_not_reported_as_success(self):
        self.session.tr.run.return_value = (0, "Test Section/backup\n")
        self.session.clash_request.side_effect = [{"providers": {}}, StageError("not found")]
        result = self.session.update_subscriptions()
        self.assertEqual((result["updated"], result["failed"]), (0, 1))

    def test_empty_or_invalid_provider_list(self):
        for response in ({}, {"providers": []}, {"providers": {}}, None):
            with self.subTest(response=response):
                self.session.clash_request.reset_mock()
                self.session.clash_request.return_value = response
                with self.assertRaises(StageError):
                    self.session.update_subscriptions()
                self.session.clash_request.assert_called_once_with("GET", "/providers/proxies")

    def test_delay_matches_forkop_allowlist(self):
        self.session.clash_request.return_value = {"delay": 42}
        self.assertEqual(self.session.server_delay("A / B", 3000), 42)
        self.session.clash_request.assert_called_once_with(
            "GET", "/proxies/A%20%2F%20B/delay?url=https%3A%2F%2Fwww.gstatic.com%2Fgenerate_204&timeout=3000"
        )

    def test_delay_unavailable(self):
        self.session.clash_request.side_effect = StageError("Unavailable")
        self.assertIsNone(self.session.server_delay("A"))

    def test_delay_invalid_timeout(self):
        for timeout in (99, 10001):
            with self.assertRaises(ValueError):
                self.session.server_delay("A", timeout)
        self.session.clash_request.assert_not_called()

    def test_other_backend(self):
        self.session.backend.name = "podkop"
        with self.assertRaises(StageError):
            self.session.update_subscriptions()
        self.session.clash_request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
