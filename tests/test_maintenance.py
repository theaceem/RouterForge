import sys
import unittest
from unittest.mock import patch

if sys.platform == "win32":
    raise unittest.SkipTest("the router emulator needs a POSIX sh (runs on Linux/macOS CI)")

import unittest

from helpers import LINK, make_env, make_job, open_session
from routerforge.errors import StageError
from routerforge.maintenance import Session
from routerforge.scenario import JobParams

NEW_LINK = "vless://22222222-2222-3333-4444-555555555555@203.0.113.77:443?type=tcp&security=reality#Node-B"


def setup_router(backend="forkop", **kw):
    r, s = make_env(**kw)
    s.backend = backend
    job = make_job(r, s, JobParams(source=LINK, ssid="HomeNet", wifi_password="supersecret1", client="Ivan"))
    res = job.execute()
    assert res["status"] in ("ok", "warn"), res
    return r, s, job.secrets["root_password"]


class MaintenanceTests(unittest.TestCase):
    def open(self, r, s, pw):
        return open_session(r, s, pw)

    def test_status(self):
        r, s, pw = setup_router()
        with self.open(r, s, pw) as m:
            st = m.status()
        self.assertEqual((st["backend"], st["service_running"], st["host"]), ("forkop", True, "192.168.50.1"))

    def test_open_finds_router_on_new_subnet_and_rejects_bad_password(self):
        r, s, pw = setup_router()
        with self.assertRaises(StageError):
            Session(s, r.factory, passwords=["wrong"], log=lambda m: None).open()

    def test_manual_subscription_refresh_uses_forkop_clash_api(self):
        r, s, pw = setup_router()
        import json
        providers = {"sub1": {"vehicleType": "HTTP"}, "local": {"vehicleType": "File"}}
        with self.open(r, s, pw) as m:
            with patch.object(m.tr, "run", side_effect=[
                (0, json.dumps({"status": 200, "body": json.dumps({"providers": providers})})),
                (0, json.dumps({"status": 204, "body": ""})),
            ]) as run:
                result = m.update_subscriptions()
        self.assertEqual((result["updated"], result["failed"]), (1, 0))
        self.assertEqual(run.call_count, 2)
        self.assertIn("forkop clash_api GET /providers/proxies", run.call_args_list[0].args[0])
        self.assertIn("forkop clash_api PUT /providers/proxies/sub1", run.call_args_list[1].args[0])

    def test_change_server(self):
        r, s, pw = setup_router()
        with self.open(r, s, pw) as m:
            before = len(m.snapshots())
            m.set_vpn(NEW_LINK)
            self.assertEqual(len(m.snapshots()), before + 1)
        self.assertEqual(r.uci("get", "forkop.main.proxy_string"), NEW_LINK)
        self.assertTrue(r.vpn_running())

    def test_failed_change_rolls_back_automatically(self):
        r, s, pw = setup_router()
        with self.open(r, s, pw) as m:
            with self.assertRaises(StageError):
                m.set_vpn("vless://u@203.0.113.9:443?type=tcp#BROKEN")
        self.assertEqual(r.uci("get", "forkop.main.proxy_string"), LINK)
        self.assertTrue(r.vpn_running())

    def test_exclusions_edit(self):
        r, s, pw = setup_router()
        with self.open(r, s, pw) as m:
            self.assertIn("gismeteo.ru", m.get_domains())
            m.set_exclusions(["one.example", "two.example"])
            self.assertEqual(m.get_domains(), ["one.example", "two.example"])
        self.assertEqual(r.uci("get", "forkop.rf_direct.destinations"), "one.example\ntwo.example")

    def _sections(self, r):
        from routerforge.backends import uci_template as U
        return [(x.name, dict((k, v) for _, k, v in x.items).get("action")) for x in
                U.parse_uci((r.root / "etc/config/forkop").read_text(encoding="utf-8")) if x.type == "section"]

    def test_exclusions_use_existing_bypass_section_without_adding_one(self):
        r, s, pw = setup_router()          # connection (rf_main) + bypass (rf_direct)
        before = self._sections(r)
        with self.open(r, s, pw) as m:
            m.set_exclusions(["x.example"])
        self.assertEqual(self._sections(r), before)
        self.assertEqual(r.uci("get", "forkop.rf_direct.destinations"), "x.example")

    def test_exclusions_find_bypass_section_by_action_not_by_name(self):
        r, s, pw = setup_router()
        r.uci("delete", "forkop.rf_direct")
        r.uci("set", "forkop.byp=section")
        r.uci("set", "forkop.byp.action=bypass")
        r.uci("set", "forkop.byp.destinations=old.example")
        with self.open(r, s, pw) as m:
            self.assertEqual(m.get_domains(), ["old.example"])
            m.set_exclusions(["new.example"])
        self.assertEqual(r.uci("get", "forkop.byp.destinations"), "new.example")
        self.assertEqual([n for n, _ in self._sections(r)].count("section_2"), 0)

    def test_exclusions_create_section_2_when_only_connection_exists(self):
        r, s, pw = setup_router()
        r.uci("delete", "forkop.rf_direct")
        self.assertEqual([a for _, a in self._sections(r)], ["connection"])
        with self.open(r, s, pw) as m:
            self.assertEqual(m.get_domains(), [])
            m.set_exclusions(["a.example", "b.example"])
            self.assertEqual(m.get_domains(), ["a.example", "b.example"])
        self.assertEqual(r.uci("get", "forkop.section_2.label"), "Section 2")
        self.assertEqual(r.uci("get", "forkop.section_2.action"), "exclusion")
        self.assertEqual(r.uci("get", "forkop.section_2.destinations"), "a.example\nb.example")
        self.assertEqual([a for _, a in self._sections(r)], ["connection", "exclusion"])
        self.assertTrue(r.vpn_running())

    def test_change_server_keeps_a_single_bypass_section(self):
        r, s, pw = setup_router()
        r.uci("delete", "forkop.rf_direct")
        r.uci("set", "forkop.byp=section")
        r.uci("set", "forkop.byp.action=bypass")
        r.uci("set", "forkop.byp.destinations=keep.example")
        with self.open(r, s, pw) as m:
            m.set_vpn(NEW_LINK)
        acts = [a for _, a in self._sections(r)]
        self.assertEqual(sum(a in ("exclusion", "bypass") for a in acts), 1)
        self.assertIn("keep.example", r.uci("get", "forkop.byp.destinations"))

    def test_wifi_change(self):
        r, s, pw = setup_router()
        with self.open(r, s, pw) as m:
            m.set_wifi("NewName", "anotherpass99", "DE")
        self.assertEqual(r.uci("get", "wireless.default_radio0.ssid"), "NewName")
        self.assertEqual(r.uci("get", "wireless.radio1.country"), "DE")
        with self.open(r, s, pw) as m, self.assertRaises(ValueError):
            m.set_wifi("X", "short")

    def test_config_rollback_to_a_snapshot(self):
        r, s, pw = setup_router()
        with self.open(r, s, pw) as m:
            good = next(x for x in m.snapshots() if x.reason == "after")
            m.set_vpn(NEW_LINK)
            self.assertEqual(r.uci("get", "forkop.main.proxy_string"), NEW_LINK)
            m.rollback(good)
        self.assertEqual(r.uci("get", "forkop.main.proxy_string"), LINK)
        self.assertTrue(r.vpn_running())

    def test_full_rollback_restores_wifi_and_vpn(self):
        r, s, pw = setup_router()
        with self.open(r, s, pw) as m:
            good = next(x for x in m.snapshots() if x.reason == "after")
            m.set_wifi("Changed", "changedpass1")
            m.rollback(good, full=True)
        self.assertEqual(r.uci("get", "wireless.default_radio0.ssid"), "HomeNet")

    def test_damaged_snapshot_is_refused(self):
        r, s, pw = setup_router()
        with self.open(r, s, pw) as m:
            snap = next(x for x in m.snapshots() if x.reason == "after")
            (snap.dir / "forkop.uci").write_bytes(b"tampered")
            with self.assertRaises(StageError):
                m.rollback(snap)

    def test_update_backend_keeps_config(self):
        r, s, pw = setup_router()
        with self.open(r, s, pw) as m:
            m.update_backend()
        self.assertEqual(r.uci("get", "forkop.main.proxy_string"), LINK)

    def test_no_backend_installed(self):
        r, s = make_env()
        with Session(s, r.factory, log=lambda m: None).open() as m:
            with self.assertRaises(StageError):
                m.set_exclusions(["a.ru"])


class MigrationTests(unittest.TestCase):
    def test_podkop_to_forkop_carries_link_and_exclusions(self):
        r, s, pw = setup_router(backend="podkop")
        s.backend = "forkop"
        with open_session(r, s, pw) as m:
            old_domains = m.get_domains()
            m.migrate_podkop_to_forkop()
            self.assertEqual(m.backend.name, "forkop")
        self.assertEqual(r.uci("get", "forkop.main.proxy_string"), LINK)
        self.assertEqual(len(r.uci("get", "forkop.rf_direct.destinations").split("\n")), len(old_domains))
        self.assertTrue(r.vpn_running())
        self.assertFalse((r.root / "etc/rc.d/S99podkop").exists())

    def test_failed_migration_restores_podkop(self):
        r, s, pw = setup_router(backend="podkop")
        s.backend = "forkop"
        with open_session(r, s, pw) as m:
            r.set_flag("forkop_broken")
            with self.assertRaises(StageError):
                m.migrate_podkop_to_forkop()
        self.assertTrue((r.root / "etc/rc.d/S99podkop").exists())
        self.assertEqual(r.uci("get", "podkop.main.proxy_string"), LINK)


if __name__ == "__main__":
    unittest.main()
