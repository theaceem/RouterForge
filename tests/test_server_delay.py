import unittest
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

from routerforge.errors import StageError
from routerforge.maintenance import Session
from routerforge.settings import Settings


class ServerDelayTests(unittest.TestCase):
    def setUp(self):
        self.session = Session(Settings(), Mock())
        self.session.clash_request = Mock(return_value={"delay": 42})

    def test_encoded_name_and_timeout(self):
        self.assertEqual(self.session.server_delay("A / # 東京", 1500), 42)
        method, path = self.session.clash_request.call_args.args
        self.assertEqual(method, "GET")
        parsed = urlsplit(path)
        self.assertEqual(parsed.path, "/proxies/A%20%2F%20%23%20%E6%9D%B1%E4%BA%AC/delay")
        self.assertEqual(parse_qs(parsed.query), {
            "timeout": ["1500"],
            "url": ["https://www.gstatic.com/generate_204"],
        })

    def test_invalid_responses(self):
        for response in ({}, None, [], {"delay": -1}, {"delay": True}, {"delay": "42"}):
            with self.subTest(response=response):
                self.session.clash_request.return_value = response
                self.assertIsNone(self.session.server_delay("proxy"))

    def test_zero_delay(self):
        self.session.clash_request.return_value = {"delay": 0}
        self.assertEqual(self.session.server_delay("proxy"), 0)

    def test_api_failure(self):
        self.session.clash_request.side_effect = StageError("Unavailable")
        self.assertIsNone(self.session.server_delay("proxy"))

    def test_invalid_timeout(self):
        for timeout in (0, 99, 10001):
            with self.subTest(timeout=timeout):
                with self.assertRaises(ValueError):
                    self.session.server_delay("proxy", timeout)
        self.session.clash_request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
