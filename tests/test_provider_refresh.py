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

    def test_remote_only_and_partial_failure(self):
        self.session.clash_request.side_effect = [
            {"providers": {
                "A / B": {"vehicleType": "HTTP"},
                "local": {"vehicleType": "File"},
                "bad": {"vehicleType": "HTTP"},
                "last": {"vehicleType": "http"},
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

    def test_empty_or_invalid_provider_list(self):
        for response in ({}, {"providers": []}, {"providers": {}}, None):
            with self.subTest(response=response):
                self.session.clash_request.reset_mock()
                self.session.clash_request.return_value = response
                with self.assertRaises(StageError):
                    self.session.update_subscriptions()
                self.session.clash_request.assert_called_once_with("GET", "/providers/proxies")

    def test_other_backend(self):
        self.session.backend.name = "podkop"
        with self.assertRaises(StageError):
            self.session.update_subscriptions()
        self.session.clash_request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
