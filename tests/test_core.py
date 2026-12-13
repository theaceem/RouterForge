import base64
import hashlib
import tempfile
import unittest
from pathlib import Path

from helpers import fake_opener
from routerforge import exclusions, links
from routerforge.backends import VpnSpec, get_backend
from routerforge.backends import uci_template as U
from routerforge.devices import check_capabilities, match_profile
from routerforge.emulator import make_image
from routerforge.errors import StageError
from routerforge.firmware import Catalog
from routerforge.settings import Settings, countries, timezones
from routerforge.util import sh_quote, version_tuple


class SettingsTests(unittest.TestCase):
    def test_defaults_valid_and_derived(self):
        s = Settings()
        self.assertEqual(s.validate(), [])
        self.assertEqual((s.lan_net, s.lan_mask, s.tz_posix), ("192.168.50.0/24", "255.255.255.0", "MSK-3"))

    def test_country_sets_timezone_and_preset(self):
        s = Settings()
        s.apply_country("DE")
        self.assertEqual((s.country, s.timezone, s.exclusion_preset), ("DE", "Europe/Berlin", ""))

    def test_every_country_timezone_exists(self):
        for code, info in countries().items():
            self.assertIn(info["tz"], timezones(), code)

    def test_roundtrip(self):
        p = Path(tempfile.mkdtemp()) / "s.json"
        s = Settings(country="KZ", timezone="Asia/Almaty", extra_direct=["a.kz"])
        s.save(p)
        self.assertEqual(Settings.load(p).extra_direct, ["a.kz"])

    def test_validate_catches_bad_values(self):
        self.assertEqual(len(Settings(country="XX", timezone="Mars/Base").validate()), 2)

    def test_subscription_update_interval_validation(self):
        self.assertEqual(Settings(subscription_update_interval="15m").validate(), [])
        self.assertIn("invalid subscription update interval", Settings(subscription_update_interval="2m").validate())

    def test_dashboard_refresh_interval_validation(self):
        self.assertEqual(Settings(dashboard_refresh_interval="30s").validate(), [])
        self.assertIn("invalid dashboard refresh interval", Settings(dashboard_refresh_interval="2s").validate())


class LinkTests(unittest.TestCase):
    def test_vless_reality(self):
        s = links.resolve_source("vless://u@example.com:443?type=tcp&security=reality#Node%20A")
        self.assertEqual((s.kind, s.servers[0].host, s.servers[0].port, s.servers[0].name), ("link", "example.com", 443, "Node A"))

    def test_xhttp_is_kept_not_discarded(self):
        s = links.resolve_source("vless://u@a.io:443?type=xhttp&security=tls#X vless://u@b.io:443?type=tcp&security=reality#R")
        self.assertEqual(len(s.servers), 2)
        self.assertEqual(s.servers[0].name, "R")  # reality/tcp preferred in the list order

    def test_subscription_base64(self):
        body = base64.b64encode(b"vless://u@h.io:443?security=reality#Z\ntrojan://p@t.io:443#T")
        s = links.resolve_source("https://sub/x", opener=lambda r: __import__("io").BytesIO(body))
        self.assertEqual((s.kind, len(s.servers)), ("subscription", 2))

    def test_subscription_unreachable_still_usable(self):
        def boom(r):
            raise OSError("down")
        s = links.resolve_source("https://sub/x", opener=boom)
        self.assertEqual((s.kind, s.servers), ("subscription", []))
        self.assertTrue(s.fetch_error)

    def test_garbage_rejected(self):
        for bad in ("", "hello world", "vless://nohostport"):
            with self.assertRaises(ValueError):
                links.resolve_source(bad)


class ExclusionTests(unittest.TestCase):
    def test_parse(self):
        d, probs = exclusions.parse_domains("a.ru # c\nhttps://B.com/x\n1.2.3.4\nbad_domain\na.ru\n// note\nz.org // hi")
        self.assertEqual(d, ["a.ru", "b.com", "z.org"])
        self.assertEqual(len(probs), 2)

    def test_preset_and_server_host(self):
        s = Settings()
        lst = exclusions.build_list(s, "extra.org", "vpn.example.net")
        self.assertIn("extra.org", lst)
        self.assertIn("vpn.example.net", lst)
        self.assertGreater(len(lst), 100)

    def test_ip_server_not_added_and_no_hardcoded_domains(self):
        lst = exclusions.build_list(Settings(exclusion_preset=""), "", "203.0.113.5")
        self.assertEqual(lst, [])


class UciTemplateTests(unittest.TestCase):
    TEXT = "# status: verified\nconfig section 'main'\n\toption a 'x y'\n\toption multi 'l1\nl2'\n\tlist ips '@@LAN_NET@@'\n\tlist d '@@DOMAINS_LIST@@'\n"

    def test_parse_multiline_and_status(self):
        secs = U.parse_uci(self.TEXT)
        self.assertEqual(secs[0].name, "main")
        self.assertEqual(dict((k, v) for _, k, v in secs[0].items)["multi"], "l1\nl2")
        self.assertEqual(U.template_status(self.TEXT), "verified")

    def test_render_expands_list_and_checks_placeholders(self):
        r = U.render(U.parse_uci(self.TEXT), {"@@LAN_NET@@": "10.0.0.0/24"}, {"@@DOMAINS_LIST@@": ["a.ru", "b.ru"]})
        self.assertEqual([v for k, key, v in r[0].items if key == "d"], ["a.ru", "b.ru"])
        with self.assertRaises(ValueError):
            U.render(U.parse_uci(self.TEXT), {}, {})

    def test_script_quotes_dangerous_values(self):
        secs = U.parse_uci("config section 'm'\n\toption x '@@LINK@@'\n")
        script = U.to_script("forkop", U.render(secs, {"@@LINK@@": "a'; rm -rf /; echo '"}))
        self.assertIn(sh_quote("a'; rm -rf /; echo '"), script)

    def test_anonymous_sections_rejected(self):
        with self.assertRaises(ValueError):
            U.to_script("p", U.parse_uci("config section\n\toption a 'b'\n"))


class BackendTests(unittest.TestCase):
    def test_merge_sections_keep_foreign_options(self):
        secs = U.parse_uci("config settings 'settings'\n\toption a '1'\n\tlist l 'x'\nconfig section 'rf'\n\toption b '2'\n")
        script = U.to_script("forkop", secs, merge=("settings",))
        self.assertNotIn("uci -q delete forkop.settings\n", script)
        self.assertIn("uci -q delete forkop.rf\n", script)
        self.assertIn("uci -q delete forkop.settings.l", script)

    def test_hwid_is_stable_and_well_formed(self):
        from routerforge.backends.base import make_hwid
        self.assertEqual(make_hwid("AA:BB:CC:DD:EE:01"), make_hwid("aa:bb:cc:dd:ee:01"))
        self.assertRegex(make_hwid("x"), r"^[0-9a-f]{4}(-[0-9a-f]{4}){3}$")
        self.assertNotEqual(make_hwid("a"), make_hwid("b"))

    def test_forkop_draft_flag_and_domain_location(self):
        b = get_backend("forkop", Settings(data_dir=tempfile.mkdtemp()))
        b.configure(VpnSpec("link", link="vless://x@h:1", domains=["a.ru"]))
        self.assertFalse(b.verified)
        self.assertEqual(b.domains_location(), ("rf_direct", "destinations", "lines"))

    def test_user_template_overrides_builtin(self):
        s = Settings(data_dir=tempfile.mkdtemp())
        (s.root / "templates").mkdir(parents=True)
        (s.root / "templates" / "forkop-link.uci").write_text("# status: verified\nconfig x 'main'\n\toption u '@@LINK@@'\n\toption d '@@DOMAINS_SPACE@@'\n")
        b = get_backend("forkop", s)
        script, exp = b.configure(VpnSpec("link", link="vless://x@h:1", domains=["a.ru", "b.ru"]))
        self.assertTrue(b.verified)
        self.assertEqual(exp["main.d"], "a.ru b.ru")
        self.assertEqual(b.domains_location(), ("main", "d", "space"))

    def test_podkop_needs_a_link(self):
        with self.assertRaises(StageError):
            get_backend("podkop").configure(VpnSpec("subscription", subscription="https://s"))


class DeviceTests(unittest.TestCase):
    def test_profiles(self):
        self.assertEqual(match_profile("xiaomi,mi-router-ax3000t").status, "verified")
        self.assertFalse(match_profile("xiaomi,mi-router-ax3000t-ubootmod").supported)
        self.assertEqual(match_profile("tplink,archer-ax23").status, "generic")

    def test_capabilities(self):
        ok = {"RELEASE": "24.10.1", "PKGMGR": "opkg", "MEM_KB": "250000", "FREE_KB": "60000"}
        self.assertEqual(check_capabilities(ok), [])
        for patch in ({"RELEASE": "23.05.5"}, {"PKGMGR": ""}, {"MEM_KB": "60000"}, {"FREE_KB": "9000"}):
            with self.assertRaises(StageError):
                check_capabilities({**ok, **patch})
        self.assertEqual(len(check_capabilities({**ok, "MEM_KB": "120000", "FREE_KB": "20000"})), 2)

    def test_version_tuple(self):
        self.assertGreater(version_tuple("25.12.6"), version_tuple("24.10.4"))
        self.assertEqual(version_tuple("SNAPSHOT"), (999,))


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.img = make_image("xiaomi,mi-router-ax3000t")
        self.sha = hashlib.sha256(self.img).hexdigest()
        name = "openwrt-25.12.6-mediatek-filogic-xiaomi_mi-router-ax3000t-squashfs-sysupgrade.bin"
        self.name = name
        profiles = {"profiles": {"xiaomi_mi-router-ax3000t": {"supported_devices": ["xiaomi,mi-router-ax3000t"],
                                  "images": [{"name": name, "type": "sysupgrade", "filesystem": "squashfs", "sha256": self.sha}]}}}
        self.files = {".versions.json": {"stable_version": "25.12.6", "versions_list": ["25.12.6"]},
                      "25.12.6/.overview.json": {"profiles": [{"id": "xiaomi_mi-router-ax3000t", "target": "mediatek/filogic",
                                                  "titles": [{"vendor": "Xiaomi", "model": "Mi Router AX3000T"}]}]},
                      "filogic/profiles.json": profiles, name: self.img}

    def cat(self):
        return Catalog(opener=fake_opener(self.files))

    def test_find_download_verify(self):
        c = self.cat()
        self.assertEqual(c.default_version(), "25.12.6")
        ref = c.find_image("25.12.6", "xiaomi,mi-router-ax3000t")
        path = c.fetch(ref, tempfile.mkdtemp())
        self.assertEqual(path.read_bytes(), self.img)
        self.assertEqual(c.search("25.12.6", "ax3000")[0].target, "mediatek/filogic")

    def test_tampered_download_is_deleted(self):
        self.files[self.name] = self.img[:-1] + b"X"
        c = self.cat()
        ref = c.find_image("25.12.6", "xiaomi,mi-router-ax3000t")
        d = Path(tempfile.mkdtemp())
        with self.assertRaises(StageError):
            c.fetch(ref, d)
        self.assertEqual(list(d.iterdir()), [])

    def test_pin_beats_published_hash(self):
        pins = {"25.12.6": {self.name: "0" * 64}}
        ref = self.cat().find_image("25.12.6", "xiaomi,mi-router-ax3000t", pins=pins)
        self.assertTrue(ref.pinned)
        with self.assertRaises(StageError):
            self.cat().fetch(ref, tempfile.mkdtemp())

    def test_unknown_board(self):
        with self.assertRaises(StageError):
            self.cat().find_image("25.12.6", "no,such-board")


if __name__ == "__main__":
    unittest.main()
