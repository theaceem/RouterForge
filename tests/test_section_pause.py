import sys
import time
import unittest

if sys.platform == "win32":
    raise unittest.SkipTest("router emulator requires a POSIX shell")

from helpers import open_session
from test_maintenance import setup_router
from routerforge.errors import StageError


class SectionPauseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.router, cls.settings, cls.password = setup_router()

    def setUp(self):
        self.r = r = self.router
        self.cfg = r.root / "etc/config/forkop"
        self.original = self.cfg.read_bytes()
        self.timer = r.root / "etc/routerforge-section-pauses"
        self.worker = r.root / "usr/lib/routerforge-section-pause"
        self.config_changes = r.root / "emu/uci-changes-forkop"
        self.r.uci("set", "forkop.hockey=section")
        self.r.uci("set", "forkop.hockey.label=Хоккей | матчи")
        self.r.uci("set", "forkop.hockey.action=connection")
        self.r.uci("set", "forkop.hockey.destinations=game.example")
        self.r.uci("set", "forkop.other=section")
        self.r.uci("set", "forkop.other.enabled=1")

    def tearDown(self):
        self.cfg.write_bytes(self.original)
        self.config_changes.unlink(missing_ok=True)
        for file in self.timer.glob("*"):
            file.unlink()

    def open(self):
        return open_session(self.r, self.settings, self.password)

    def state(self, name):
        with self.open() as session:
            return next(s for s in session.routing_sections()["sections"] if s.name == name)

    def test_timers_only_change_chosen_sections_and_resume_with_app_closed(self):
        now = int(time.time())
        with self.open() as m:
            self.assertEqual(len([s for s in m.routing_sections()["sections"] if s.name == "hockey"]), 1)
            m.change_section_pause("hockey", 3600)
            m.change_section_pause("other", 18000)
        first = self.state("hockey")
        self.assertIn("Хоккей", first.label)
        self.assertFalse(first.enabled)
        self.assertLessEqual(abs(first.deadline - now - 3600), 20)
        self.assertLessEqual(abs(self.state("other").deadline - now - 18000), 20)
        self.assertEqual(self.r.uci("get", "forkop.hockey.destinations"), "game.example")
        self.assertTrue((self.r.root / "etc/rc.d/S98routerforge_section_pause").exists())
        self.assertTrue((self.r.root / "run/routerforge_section_pause").exists())
        (self.timer / "hockey").write_text(f"{now-1} missing\n")
        with self.open() as m:
            code, out = m.tr.run(f'sh "{self.worker}" tick')
            self.assertEqual((code, out.strip()), (0, "RF_OK"))
        self.assertTrue(self.state("hockey").enabled)
        self.assertEqual(self.r.uci("get", "forkop.hockey.enabled"), "")
        self.assertFalse(self.state("other").enabled)

    def test_manual_pause_is_not_restored_by_tick_and_can_be_resumed(self):
        with self.open() as m:
            m.change_section_pause("other", 0)
            self.assertEqual(m.tr.run(f'sh "{self.worker}" tick')[0], 0)
        self.assertEqual(self.state("other").deadline, 0)
        with self.open() as m:
            m.change_section_pause("other", None)
        self.assertTrue(self.state("other").enabled)
        self.assertEqual(self.r.uci("get", "forkop.other.enabled"), "1")
        self.assertFalse((self.timer / "other").exists())

    def test_rejects_unsaved_edits_and_referenced_dns_section(self):
        self.config_changes.write_text("forkop.settings.fake='test'")
        with self.open() as m:
            with self.assertRaises(StageError):
                m.change_section_pause("other", 0)
        self.config_changes.unlink()
        self.r.uci("set", "forkop.settings.dns_detour_enabled=1")
        self.r.uci("set", "forkop.settings.dns_detour_section=other")
        with self.open() as m:
            with self.assertRaises(StageError):
                m.change_section_pause("other", 0)
            with self.assertRaises(ValueError):
                m.change_section_pause("other; echo no", 0)
        self.assertTrue(self.state("other").enabled)

    def test_failed_apply_reverts_only_its_toggle(self):
        init = self.r.root / "etc/init.d/forkop"
        original = init.read_bytes()
        init.write_text('#!/bin/sh\n[ "$(uci -q get forkop.other.enabled)" = 1 ] || exit 1\n'
                        'touch "$RF_ROOT/run/sing-box"\n')
        try:
            with self.open() as m:
                with self.assertRaises(StageError):
                    m.change_section_pause("other", 0)
            self.assertTrue(self.state("other").enabled)
            self.assertFalse((self.timer / "other").exists())
            self.assertEqual(self.r.uci("get", "forkop.hockey.destinations"), "game.example")
        finally:
            init.write_bytes(original)
