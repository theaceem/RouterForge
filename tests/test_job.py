import sys
import unittest

if sys.platform == "win32":
    raise unittest.SkipTest("the router emulator needs a POSIX sh (runs on Linux/macOS CI)")

import csv
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import BASE_IP, LINK, SERVER_IP, SUB_URL, make_env, make_job
from routerforge import links
from routerforge.emulator import make_image
from routerforge.scenario import JobParams
from routerforge.secrets_store import load_secrets

SUB_BODY = f"{LINK}\n"


def params(**kw):
    base = dict(source=LINK, ssid="HomeNet", wifi_password="supersecret1", client="Ivan")
    base.update(kw)
    return JobParams(**base)


class FullRunTests(unittest.TestCase):
    def test_link_run_end_to_end(self):
        r, s = make_env()
        job = make_job(r, s, params())
        res = job.execute()
        self.assertEqual(res["status"], "warn", res)           # warn = unverified Forkop template, by design
        self.assertTrue(any("DRAFT" in w for w in job.warnings))
        self.assertTrue(r.vpn_running())
        self.assertEqual(r.lan_ip(), "192.168.50.1")
        self.assertEqual(r.uci("get", "system.@system[0].timezone"), "MSK-3")
        self.assertEqual(r.uci("get", "wireless.radio1.country"), "RU")
        self.assertEqual(r.uci("get", "wireless.default_radio1.ssid"), "HomeNet")
        self.assertEqual(r.uci("get", "wireless.default_radio0.encryption"), "psk2")
        # report, secrets, journal, snapshots, handout
        d = job.report_dir
        for f in ("report.json", "report.txt", "secrets.txt", "handout.pdf"):
            self.assertTrue((d / f).is_file(), f)
        sec = load_secrets(d / "secrets.txt")
        self.assertEqual(sec["wifi_password"], "supersecret1")
        self.assertEqual(len(sec["root_password"]), 16)
        self.assertNotIn("supersecret1", (d / "report.txt").read_text())
        with open(s.root / "journal.csv", encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(rows[0]["client"], "Ivan")
        self.assertTrue(job.snap_before.has("config.tar.gz") and job.snap_before.has("factory.bin"))
        self.assertTrue(job.snap_after.has("forkop.uci"))
        # new root password really works, the empty one does not
        from routerforge.errors import AuthError
        r.factory("192.168.50.1", [sec["root_password"]])
        with self.assertRaises(AuthError):
            r.factory("192.168.50.1", [""])

    def test_subscription_run_uses_the_real_forkop_schema(self):
        r, s = make_env()
        with mock.patch.object(links, "fetch_subscription", return_value=SUB_BODY):
            job = make_job(r, s, params(source=SUB_URL))
            res = job.execute()
        self.assertIn(res["status"], ("ok", "warn"), res)
        self.assertEqual(r.uci("get", "forkop.rf_sub.url"), SUB_URL)
        self.assertEqual(r.uci("get", "forkop.rf_sub.section"), "rf_main")
        self.assertEqual(r.uci("get", "forkop.settings.dns_detour_section"), "rf_main")
        hdr = r.uci("get", "forkop.rf_sub.header")
        self.assertIn("X-Device-Model: Xiaomi Mi Router AX3000T", hdr)
        self.assertRegex(hdr, r"X-HWID: [0-9a-f]{4}(-[0-9a-f]{4}){3}")
        self.assertIn("192.168.50.0/24", r.uci("get", "forkop.rf_main.fully_routed_ips"))
        self.assertIn("gismeteo.ru", r.uci("get", "forkop.rf_direct.destinations"))
        self.assertTrue(r.vpn_running())

    def test_settings_section_is_merged_not_wiped(self):
        r, s = make_env()
        # the installer's default settings section carries options RouterForge must not touch
        job = make_job(r, s, params(source=SUB_URL))
        with mock.patch.object(links, "fetch_subscription", return_value=SUB_BODY):
            job.execute()
        self.assertEqual(r.uci("get", "forkop.settings.dns_type"), "doh")

    def test_foreign_connection_sections_are_removed_on_fresh_setup(self):
        r, s = make_env()
        from routerforge.emulator import FakeRouter  # noqa: F401
        job = make_job(r, s, params(source=SUB_URL))
        with mock.patch.object(links, "fetch_subscription", return_value=SUB_BODY):
            # pre-create what a hand-made LuCI config would have
            job.execute()
            r.uci("set", "forkop.section_old=section")
            r.uci("set", "forkop.section_old.action=connection")
            second = make_job(r, s, params(source=SUB_URL, root_password=job.secrets["root_password"]))
            second.execute()
        self.assertEqual(r.uci("get", "forkop.section_old"), "")           # foreign section removed
        self.assertEqual(r.uci("get", "forkop.rf_sub.url"), SUB_URL)

    def test_podkop_backend_run(self):
        r, s = make_env()
        s.backend = "podkop"
        job = make_job(r, s, params())
        res = job.execute()
        self.assertEqual(res["status"], "ok", res)
        self.assertEqual(r.uci("get", "podkop.main.proxy_string"), LINK)

    def test_country_timezone_language_settings_reach_the_router(self):
        r, s = make_env()
        s.apply_country("KZ")
        s.exclusion_preset = ""
        s.extra_direct = ["bank.kz"]
        job = make_job(r, s, params())
        self.assertIn(job.execute()["status"], ("ok", "warn"))
        self.assertEqual(r.uci("get", "system.@system[0].timezone"), "<+05>-5")
        self.assertEqual(r.uci("get", "wireless.radio0.country"), "KZ")
        self.assertEqual(r.uci("get", "forkop.rf_direct.destinations").split("\n"), ["bank.kz"])

    def test_encrypted_secrets(self):
        r, s = make_env()
        s.encrypt_secrets = True
        job = make_job(r, s, params(secrets_passphrase="correct horse"))
        job.execute()
        d = job.report_dir
        self.assertTrue((d / "secrets.enc").is_file())
        self.assertFalse((d / "secrets.txt").exists())
        self.assertEqual(load_secrets(d / "secrets.enc", "correct horse")["ssid"], "HomeNet")
        with self.assertRaises(ValueError):
            load_secrets(d / "secrets.enc", "nope")

    def test_encryption_without_passphrase_refused_before_touching_router(self):
        r, s = make_env()
        s.encrypt_secrets = True
        res = make_job(r, s, params()).execute()
        self.assertEqual(res["status"], "fail")
        self.assertEqual(r.lan_ip(), "192.168.1.1")


class RefusalTests(unittest.TestCase):
    def assert_untouched(self, r):
        self.assertEqual(r.lan_ip(), "192.168.1.1")
        self.assertEqual(r.uci("get", "wireless.default_radio0.ssid"), "OpenWrt")

    def test_stock_firmware_gives_instructions(self):
        r, s = make_env(state="stock", board="")
        res = make_job(r, s, params()).execute()
        self.assertEqual(res["status"], "fail")
        self.assertIn("stock firmware", res["error"]["msg"])

    def test_stock_ax3000t_hint_mentions_xmir(self):
        r, s = make_env(state="stock")
        r.set(board="xiaomi,mi-router-ax3000t")
        (r.root / "tmp/sysinfo").mkdir(parents=True, exist_ok=True)
        (r.root / "tmp/sysinfo/board_name").write_text("xiaomi,mi-router-ax3000t\n")
        (r.root / "etc/openwrt_release").unlink(missing_ok=True)
        res = make_job(r, s, params()).execute()
        self.assertEqual(res["status"], "fail")
        self.assertIn("XMiR", res["error"]["hint"])

    def test_ubootmod_refused(self):
        r, s = make_env(board="xiaomi,mi-router-ax3000t-ubootmod")
        res = make_job(r, s, params()).execute()
        self.assertEqual(res["status"], "fail")
        self.assertIn("not supported", res["error"]["msg"])
        self.assert_untouched(r)

    def test_wrong_model_selected(self):
        r, s = make_env()
        res = make_job(r, s, params(model="some-other-model")).execute()
        self.assertEqual(res["status"], "fail")
        self.assertIn("Selected", res["error"]["msg"])
        self.assert_untouched(r)

    def test_low_ram_and_low_flash_refused(self):
        for kw, word in (({"mem_kb": 60000}, "RAM"), ({"free_kb": 9000}, "flash")):
            r, s = make_env(**kw)
            res = make_job(r, s, params()).execute()
            self.assertEqual(res["status"], "fail", kw)
            self.assertIn(word, res["error"]["msg"])
            self.assert_untouched(r)

    def test_old_openwrt_refused(self):
        r, s = make_env(release="23.05.5")
        res = make_job(r, s, params()).execute()
        self.assertEqual(res["status"], "fail")
        self.assertIn("too old", res["error"]["msg"])

    def test_generic_board_is_accepted_with_warning(self):
        r, s = make_env(board="tplink,archer-ax23", model="TP-Link Archer AX23")
        job = make_job(r, s, params())
        self.assertIn(job.execute()["status"], ("ok", "warn"))
        self.assertTrue(any("generic" in w for w in job.warnings))

    def test_no_internet_stops_before_install(self):
        r, s = make_env()
        r.set_flag("net_down")
        res = make_job(r, s, params()).execute()
        self.assertEqual(res["status"], "fail")
        self.assertFalse((r.root / "etc/init.d/forkop").exists())

    def test_bad_wifi_inputs_rejected_early(self):
        r, s = make_env()
        for ssid, pw in (("", "supersecret1"), ("Home", "short"), ("Home", "пароль-не-ascii-1")):
            res = make_job(r, s, params(ssid=ssid, wifi_password=pw)).execute()
            self.assertEqual(res["status"], "fail")
        self.assertEqual(r.lan_ip(), "192.168.1.1")

    def test_cancel(self):
        r, s = make_env()
        job = make_job(r, s, params())
        calls = {"n": 0}

        def cancelled():
            calls["n"] += 1
            return calls["n"] > 12
        job.h.cancelled = cancelled
        self.assertEqual(job.execute()["status"], "cancelled")


class FailureAndRollbackTests(unittest.TestCase):
    def test_broken_link_rolls_back_to_previous_working_config(self):
        r, s = make_env()
        first = make_job(r, s, params())
        self.assertIn(first.execute()["status"], ("ok", "warn"))
        good = r.uci("get", "forkop.main.proxy_string")
        self.assertTrue(r.vpn_running())
        root_pw = first.secrets["root_password"]
        second = make_job(r, s, params(source="vless://u@203.0.113.99:443?type=tcp#BROKEN", root_password=root_pw))
        res = second.execute()
        self.assertEqual(res["status"], "fail")
        self.assertIn("did not start", res["error"]["msg"])
        self.assertEqual(r.uci("get", "forkop.main.proxy_string"), good)       # old config is back
        self.assertTrue(r.vpn_running())                                          # and running again

    def test_install_failure_leaves_router_usable(self):
        r, s = make_env()
        r.set_flag("github_down")
        res = make_job(r, s, params()).execute()
        self.assertEqual(res["status"], "fail")
        self.assertIn("installer", res["error"]["msg"])

    def test_vpn_not_effective_is_a_hard_failure(self):
        r, s = make_env()
        job = make_job(r, s, params())
        job.h.pc_exit_ip = lambda: BASE_IP        # traffic still leaves via the home IP
        res = job.execute()
        self.assertEqual(res["status"], "fail")
        self.assertIn("PC exits via the VPN server", res["error"]["msg"])

    def test_exit_ip_unknown_is_only_a_warning(self):
        r, s = make_env()
        job = make_job(r, s, params())
        job.h.pc_exit_ip = lambda: ""
        res = job.execute()
        self.assertEqual(res["status"], "warn")


class FlashingTests(unittest.TestCase):
    def test_initramfs_to_permanent_openwrt(self):
        r, s = make_env(state="initramfs")
        img = Path(tempfile.mkdtemp()) / "fw.bin"
        img.write_bytes(make_image("xiaomi,mi-router-ax3000t", "25.12.6"))
        job = make_job(r, s, params(firmware_path=str(img)))
        res = job.execute()
        self.assertIn(res["status"], ("ok", "warn"), res)
        self.assertEqual(job.firmware_installed, "25.12.6")
        r._load()
        self.assertEqual(r.st["state"], "openwrt")
        self.assertTrue(r.vpn_running())
        self.assertTrue(any(x["stage"] == "firmware" and "installed" in x["detail"] for x in job.stage_log))

    def test_image_for_another_board_is_rejected_by_sysupgrade_check(self):
        r, s = make_env(state="initramfs")
        img = Path(tempfile.mkdtemp()) / "fw.bin"
        img.write_bytes(make_image("other,board"))
        res = make_job(r, s, params(firmware_path=str(img))).execute()
        self.assertEqual(res["status"], "fail")
        self.assertIn("rejected", res["error"]["msg"])
        r._load()
        self.assertEqual(r.st["state"], "initramfs")     # nothing was flashed

    def test_tiny_file_is_not_a_firmware(self):
        r, s = make_env(state="initramfs")
        img = Path(tempfile.mkdtemp()) / "fw.bin"
        img.write_bytes(b"x" * 1000)
        res = make_job(r, s, params(firmware_path=str(img))).execute()
        self.assertEqual(res["status"], "fail")


if __name__ == "__main__":
    unittest.main()
