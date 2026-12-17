"""GUI smoke test: builds the real window against the demo router and runs a setup through the UI.
Skipped when PySide6 is not installed (it is installed in the GUI CI job)."""
import os
import sys
import time
import unittest

if sys.platform == "win32":
    raise unittest.SkipTest("emulator needs a POSIX sh")
try:
    import PySide6  # noqa: F401
except ImportError:
    raise unittest.SkipTest("PySide6 not installed")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from helpers import LINK  # noqa: E402
from routerforge.gui.app import MainWindow, Runtime  # noqa: E402
from routerforge.i18n import set_language  # noqa: E402
from routerforge.settings import Settings  # noqa: E402
import tempfile  # noqa: E402


class GuiSmoke(unittest.TestCase):
    def test_setup_through_the_ui(self):
        app = QApplication.instance() or QApplication([])
        set_language("en")
        s = Settings(data_dir=tempfile.mkdtemp(), language="en")
        win = MainWindow(s, Runtime(demo=True), "dark")
        page = win.setup
        page.source.setPlainText(LINK)
        page.ssid.setText("UiNet")
        page.wpw.setText("uipassword12")
        page.start_job()
        deadline = time.time() + 90
        while page.worker.isRunning() and time.time() < deadline:
            app.processEvents()
            time.sleep(0.05)
        for _ in range(20):
            app.processEvents()
        self.assertTrue(page.result.text().startswith("Done"), page.result.text())
        self.assertTrue(page.open_btn.isVisibleTo(win) or page.report_dir)


class GuiLiveSettings(unittest.TestCase):
    def test_language_and_theme_apply_without_restart(self):
        from unittest import mock
        app = QApplication.instance() or QApplication([])
        set_language("en")
        s = Settings(data_dir=tempfile.mkdtemp(), language="en", theme="dark")
        win = MainWindow(s, Runtime(demo=True), "dark")
        try:
            self.assertEqual([b.text() for b in win.nav], ["Home", "Setup", "Maintenance", "Snapshots", "Settings", "Diagnostics"])
            self.assertEqual(win.nav[1].text(), "Setup")
            win.prefs.lang.setCurrentIndex(win.prefs.lang.findData("ru"))
            win.prefs.theme.setCurrentIndex(win.prefs.theme.findData("light"))
            with mock.patch.object(Settings, "save", lambda self, path=None: None):
                win.prefs.save()
            self.assertEqual(win.nav[1].text(), "Настройка")
            self.assertEqual(win.setup.start.text(), "Старт")
            self.assertEqual(win.mode, "light")
            self.assertEqual((s.language, s.theme), ("ru", "light"))
        finally:
            set_language("en")


class GuiWindowsIcon(unittest.TestCase):
    def test_icon_has_native_sizes_for_scaling(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as data_dir:
            win = MainWindow(Settings(data_dir=data_dir, language="en"), Runtime(demo=True), "dark")
            try:
                self.assertFalse(app.windowIcon().isNull())
                sizes = {(size.width(), size.height()) for size in win.windowIcon().availableSizes()}
                self.assertTrue({(16, 16), (32, 32), (48, 48), (256, 256)} <= sizes, sizes)
            finally:
                win.close()
                app.processEvents()


class GuiHomeMaintenance(unittest.TestCase):
    def test_home_actions_use_validated_router_and_open_from_home(self):
        from unittest import mock
        app = QApplication.instance() or QApplication([])
        set_language("en")
        with tempfile.TemporaryDirectory() as data_dir:
            win = MainWindow(Settings(data_dir=data_dir, language="en"), Runtime(demo=True), "dark")
            try:
                home, maintenance = win.dashboard, win.maintenance
                self.assertEqual(home.subscription_btn.text(), "Change subscription")
                self.assertEqual(home.exclusions_btn.text(), "Exclusion list")
                with mock.patch.object(maintenance, "op_vpn") as vpn, \
                     mock.patch.object(maintenance, "op_exclusions") as exclusions_op, \
                     mock.patch("routerforge.gui.app.message") as message:
                    home.subscription_btn.click()
                    vpn.assert_not_called()
                    message.assert_called_once()
                    home.host.setText("192.0.2.1")
                    home.pw.setText("demo-test-only")
                    home._connected, home._router_id = True, "test-router"
                    home.subscription_btn.click()
                    home.exclusions_btn.click()
                    scope = dict(origin=home, connection=("192.0.2.1", ["demo-test-only"]),
                                 expected_rid="test-router")
                    vpn.assert_called_once_with(**scope)
                    exclusions_op.assert_called_once_with(**scope)
                    self.assertIs(win.stack.currentWidget(), home)
                    home.host.textEdited.emit("192.0.2.2")
                    self.assertFalse(home._connected)
                    home.exclusions_btn.click()
                    exclusions_op.assert_called_once()
            finally:
                win.close()
                app.processEvents()

    def test_home_refresh_accepts_forkop_remote_provider(self):
        import json
        from unittest import mock
        from test_maintenance import setup_router

        app = QApplication.instance() or QApplication([])
        router, settings, password = setup_router()
        provider = "Test Section/backup"
        (router.root / "emu/providers.json").write_text(json.dumps({
            provider: {"vehicleType": "Remote"},
            "local": {"vehicleType": "Local"},
        }))
        runtime = Runtime()
        runtime.router = router
        win = MainWindow(settings, runtime, "dark")
        try:
            home = win.dashboard
            home.host.setText(router.lan_ip())
            home.pw.setText(password)
            with mock.patch("routerforge.gui.app.message") as message:
                home.refresh_btn.click()
                deadline = time.monotonic() + 15
                while not home.update_btn.isEnabled() and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(0.01)
                self.assertTrue(home.update_btn.isEnabled())
                home.update_btn.click()
                deadline = time.monotonic() + 15
                while not home.update_btn.isEnabled() and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(0.01)
                self.assertTrue(home.update_btn.isEnabled())
                self.assertEqual(message.call_count, 1)
                log = (router.root / "emu/provider_refreshes.jsonl").read_text().splitlines()
                self.assertEqual([json.loads(line) for line in log], [provider])
        finally:
            win.close()
            app.processEvents()

    def test_vpn_dialog_cannot_submit_blank_source(self):
        from PySide6.QtWidgets import QDialogButtonBox
        from routerforge.gui.app import VpnDialog
        app = QApplication.instance() or QApplication([])
        dlg = VpnDialog(None)
        try:
            apply = dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
            self.assertFalse(apply.isEnabled())
            dlg.source.setPlainText("  \n")
            self.assertFalse(apply.isEnabled())
            dlg.source.setPlainText(LINK)
            self.assertTrue(apply.isEnabled())
        finally:
            dlg.close()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()


class GuiSectionPause(unittest.TestCase):
    def test_select_section_and_duration_or_resume(self):
        from routerforge.gui.app import SectionPauseDialog
        from routerforge.section_pause import Section

        app = QApplication.instance() or QApplication([])
        set_language("en")
        dlg = SectionPauseDialog(None, [
            Section("hockey", "Hockey", "connection", True, None),
            Section("other", "Other", "connection", False, 0),
            Section("bypass", "Bypass", "exclusion", False, None),
        ])
        self.assertEqual(dlg.selection(), ("hockey", 3600))
        dlg.duration.setCurrentIndex(1)
        self.assertEqual(dlg.selection(), ("hockey", 18000))
        dlg.duration.setCurrentIndex(2)
        self.assertEqual(dlg.selection(), ("hockey", 0))
        dlg.section.setCurrentIndex(1)
        self.assertEqual(dlg.selection(), ("other", None))
        self.assertEqual(dlg.apply.text(), "Resume now")
        dlg.section.setCurrentIndex(2)
        self.assertFalse(dlg.apply.isEnabled())
        dlg.close()
