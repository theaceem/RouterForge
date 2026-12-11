import io
import sys
import unittest
from contextlib import redirect_stdout

from helpers import LINK, make_env
from routerforge import cli
from routerforge.backends.forkop import export_template
from routerforge.backends import uci_template as U

LUCI_EXPORT = """package forkop

config settings 'settings'
	option dns_type 'doh'

config section 'main'
	option action 'connection'
	option subscription_url 'https://sub.example.com/token'
	list fully_routed_ips '192.168.50.0/24'

config section 'direct'
	option action 'exclusion'
	option destinations 'a.ru
b.ru
c.ru
d.ru'
"""


class TemplateExportTests(unittest.TestCase):
    def test_export_replaces_secrets_and_lists(self):
        text = export_template(LUCI_EXPORT, "subscription", "192.168.50.0/24")
        self.assertNotIn("token", text)
        self.assertIn("@@SUBSCRIPTION@@", text)
        self.assertIn("@@LAN_NET@@", text)
        self.assertIn("@@DOMAINS_LINES@@", text)
        self.assertIn("status: draft", text)
        # and it round-trips through our own parser/renderer
        secs = U.parse_uci(text)
        self.assertEqual([s.name for s in secs], ["settings", "main", "direct"])
        U.render(secs, {"@@SUBSCRIPTION@@": "https://x", "@@LAN_NET@@": "10.0.0.0/24", "@@DOMAINS_LINES@@": "z.org"})

    def test_link_kind(self):
        text = export_template("config section 'main'\n\toption proxy_string 'vless://u@h:443#x'\n", "link")
        self.assertIn("@@LINK@@", text)
        self.assertNotIn("vless://u@h", text)

    def test_redact(self):
        out = cli.redact("option proxy_string 'vless://secret@h:1'\noption api_key 'abc'\n")
        self.assertNotIn("secret", out)
        self.assertNotIn("abc", out)


class CliTests(unittest.TestCase):
    def test_countries_and_timezones(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(cli.main(["countries"]), 0)
            self.assertEqual(cli.main(["timezones"]), 0)
        self.assertIn("Europe/Moscow", buf.getvalue())

    @unittest.skipIf(sys.platform == "win32", "emulator needs POSIX sh")
    def test_demo_setup_end_to_end(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli.main(["--demo", "--lang", "en", "setup", "--source", LINK, "--ssid", "DemoNet",
                             "--wifi-password", "demopass123", "--yes"])
        self.assertEqual(code, 0, buf.getvalue()[-800:])
        self.assertIn("Result: WARN", buf.getvalue())

    @unittest.skipIf(sys.platform == "win32", "emulator needs POSIX sh")
    def test_bad_input_is_a_clean_error(self):
        err = io.StringIO()
        import contextlib
        with contextlib.redirect_stderr(err), redirect_stdout(io.StringIO()):
            code = cli.main(["--demo", "setup", "--source", "garbage", "--ssid", "x", "--wifi-password", "demopass123", "--yes"])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
