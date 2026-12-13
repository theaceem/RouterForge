import unittest
from unittest.mock import Mock, call

from routerforge.errors import StageError
from routerforge.maintenance import Session
from routerforge.settings import Settings


def groups(current):
    return {"VPN": {"current": current, "members": ["old", "new"]}}


class ServerSwitchTests(unittest.TestCase):
    def setUp(self):
        self.session = Session(Settings(), Mock())
        self.session.server_groups = Mock(return_value=groups("old"))
        self.session.clash_request = Mock()

    def test_success(self):
        self.session.server_groups.side_effect = [groups("old"), groups("new")]
        self.session.select_server("VPN", "new")
        self.session.clash_request.assert_called_once_with("PUT", "/proxies/VPN", {"name": "new"})

    def test_noop(self):
        self.session.select_server("VPN", "old")
        self.session.clash_request.assert_not_called()

    def test_missing_server(self):
        with self.assertRaises(StageError):
            self.session.select_server("VPN", "missing")
        self.session.clash_request.assert_not_called()

    def test_rollback_after_failed_verification(self):
        self.session.server_groups.side_effect = [groups("old"), groups("old"), groups("old")]
        with self.assertRaisesRegex(StageError, "previous server restored"):
            self.session.select_server("VPN", "new")
        self.assertEqual(self.session.clash_request.call_args_list, [
            call("PUT", "/proxies/VPN", {"name": "new"}),
            call("PUT", "/proxies/VPN", {"name": "old"}),
        ])

    def test_rollback_failure(self):
        self.session.clash_request.side_effect = [StageError("switch"), StageError("rollback")]
        with self.assertRaisesRegex(StageError, "rollback could not be verified"):
            self.session.select_server("VPN", "new")


if __name__ == "__main__":
    unittest.main()
