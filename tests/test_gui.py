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


if __name__ == "__main__":
    unittest.main()
