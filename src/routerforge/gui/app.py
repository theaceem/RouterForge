"""RouterForge GUI (PySide6). All logic lives in the core; this file only wires widgets to it."""
from __future__ import annotations

import sys
import time
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QStackedWidget,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import __version__, exclusions, links
from ..backends import get_backend
from ..backends import uci_template as U
from ..devices import PROFILES
from ..errors import StageError
from ..i18n import set_language, t
from ..maintenance import Session
from ..scenario import STAGES, Hooks, Job, JobParams, gen_password
from ..settings import Settings, countries, timezones
from ..snapshots import list_snapshots
from . import strings  # noqa: F401  (registers GUI strings)
from .theme import TOKENS, qss, resolve


# ----------------------------------------------------------------- runtime (real or demo)
class Runtime:
    def __init__(self, demo: bool = False):
        self.demo = demo
        self.router = None
        if demo:
            from ..emulator import FakeRouter
            self.router = FakeRouter()

    def factory(self):
        if self.router:
            return self.router.factory
        from ..transport import make_paramiko_transport
        return make_paramiko_transport

    def hooks(self) -> Hooks:
        from .. import cli
        if self.router:
            r = self.router
            return Hooks(pc_exit_ip=lambda: "203.0.113.50" if r.vpn_running() else "198.51.100.7")
        return Hooks(pc_exit_ip=cli.pc_exit_ip, renew_dhcp=cli.renew_dhcp)


# ----------------------------------------------------------------- workers
class LogBus(QObject):
    line = Signal(str)


class CallWorker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn())
        except StageError as exc:
            self.failed.emit(exc.msg + (f"\n→ {exc.hint}" if exc.hint else ""))
        except Exception as exc:  # shown to the user, never crashes the UI
            self.failed.emit(str(exc))


class JobWorker(QThread):
    log = Signal(str)
    stage = Signal(str, str, str)
    result = Signal(object)

    def __init__(self, job: Job):
        super().__init__()
        self.job = job
        self._cancel = False
        job.h.on_log = self.log.emit
        job.h.on_stage = lambda name, state, detail="": self.stage.emit(name, state, detail)
        job.h.cancelled = lambda: self._cancel

    def cancel(self):
        self._cancel = True

    def run(self):
        self.result.emit(self.job.execute())


# ----------------------------------------------------------------- small widget helpers
def card() -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(18, 16, 18, 16)
    lay.setSpacing(10)
    return f, lay


def label(text: str, name: str = "") -> QLabel:
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(True)
    return lb


def field(title: str, widget: QWidget) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    lay.addWidget(label(title, "muted"))
    lay.addWidget(widget)
    return w


def message(parent, text: str, error: bool = False):
    (QMessageBox.warning if error else QMessageBox.information)(parent, "RouterForge", text)


# ----------------------------------------------------------------- setup page
class SetupPage(QWidget):
    GLYPH = {"pending": ("○", "muted"), "run": ("●", "accent"), "done": ("✓", "ok"), "fail": ("✗", "danger")}

    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.worker = None
        self.servers: list = []
        self.t_start = 0.0
        self.stage_started: dict = {}
        self.report_dir = ""
        root = QHBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(18)

        # ---- left: form
        form_card, fl = card()
        head = QHBoxLayout()
        head.addWidget(label(t("ui.setup"), "h1"))
        self.badge = QLabel(t("ui.experimental"))
        self.badge.setObjectName("badge")
        head.addStretch(1)
        head.addWidget(self.badge)
        fl.addLayout(head)
        self.source = QPlainTextEdit()
        self.source.setPlaceholderText(t("ui.source_ph"))
        self.source.setFixedHeight(64)
        fl.addWidget(field(t("ui.source"), self.source))
        row = QHBoxLayout()
        self.load_btn = QPushButton(t("ui.load_servers"))
        self.load_btn.clicked.connect(self.load_servers)
        row.addWidget(self.load_btn)
        row.addStretch(1)
        fl.addLayout(row)
        self.server = QComboBox()
        self.server.addItem(t("ui.server_auto"), "")
        fl.addWidget(field(t("ui.server"), self.server))
        self.client = QLineEdit()
        fl.addWidget(field(t("ui.client"), self.client))
        self.ssid = QLineEdit()
        fl.addWidget(field(t("ui.ssid"), self.ssid))
        pw_row = QHBoxLayout()
        self.wpw = QLineEdit()
        self.wpw.setEchoMode(QLineEdit.Password)
        gen = QPushButton(t("ui.generate"))
        gen.clicked.connect(lambda: (self.wpw.setText(gen_password(12)), self.wpw.setEchoMode(QLineEdit.Normal)))
        pw_row.addWidget(self.wpw, 1)
        pw_row.addWidget(gen)
        pw_box = QWidget()
        pw_box.setLayout(pw_row)
        pw_row.setContentsMargins(0, 0, 0, 0)
        fl.addWidget(field(t("ui.wifipw"), pw_box))
        self.model = QComboBox()
        self.model.addItem(t("ui.model_auto"), "auto")
        for p in PROFILES:
            if p.supported:
                self.model.addItem(p.title, p.key)
        fl.addWidget(field(t("ui.model"), self.model))
        self.adv_toggle = QPushButton("▸ " + t("ui.advanced"))
        self.adv_toggle.setObjectName("link")
        self.adv_toggle.clicked.connect(self.toggle_adv)
        fl.addWidget(self.adv_toggle)
        self.adv = QWidget()
        al = QVBoxLayout(self.adv)
        al.setContentsMargins(0, 0, 0, 0)
        self.host = QLineEdit()
        self.rootpw = QLineEdit()
        self.rootpw.setEchoMode(QLineEdit.Password)
        self.fw = QLineEdit()
        fw_btn = QPushButton(t("ui.browse"))
        fw_btn.clicked.connect(self.pick_fw)
        fw_row = QHBoxLayout()
        fw_row.setContentsMargins(0, 0, 0, 0)
        fw_row.addWidget(self.fw, 1)
        fw_row.addWidget(fw_btn)
        fw_box = QWidget()
        fw_box.setLayout(fw_row)
        al.addWidget(field(t("ui.host"), self.host))
        al.addWidget(field(t("ui.rootpw"), self.rootpw))
        al.addWidget(field(t("ui.firmware"), fw_box))
        self.adv.setVisible(False)
        fl.addWidget(self.adv)
        fl.addStretch(1)
        root.addWidget(form_card, 5)

        # ---- right: progress
        prog_card, pl = card()
        top = QHBoxLayout()
        self.total = label("0:00", "h1")
        top.addWidget(label(t("ui.total"), "muted"))
        top.addWidget(self.total)
        top.addStretch(1)
        pl.addLayout(top)
        self.steps = QListWidget()
        self.steps.setObjectName("steps")
        self.steps.setSelectionMode(QListWidget.NoSelection)
        for name in STAGES:
            self.steps.addItem(QListWidgetItem())
        pl.addWidget(self.steps, 1)
        self.result = label("", "h2")
        pl.addWidget(self.result)
        self.open_btn = QPushButton(t("ui.open_folder"))
        self.open_btn.clicked.connect(self.open_folder)
        self.open_btn.hide()
        pl.addWidget(self.open_btn)
        self.log_toggle = QPushButton("▸ " + t("ui.log"))
        self.log_toggle.setObjectName("link")
        self.log_toggle.clicked.connect(self.toggle_log)
        pl.addWidget(self.log_toggle)
        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(150)
        self.log.hide()
        pl.addWidget(self.log)
        btns = QHBoxLayout()
        self.start = QPushButton(t("ui.start"))
        self.start.setObjectName("primary")
        self.start.clicked.connect(self.start_job)
        self.stop = QPushButton(t("ui.stop"))
        self.stop.setObjectName("danger")
        self.stop.setEnabled(False)
        self.stop.clicked.connect(self.stop_job)
        btns.addWidget(self.stop)
        btns.addStretch(1)
        btns.addWidget(self.start)
        pl.addLayout(btns)
        root.addWidget(prog_card, 4)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.reset_steps()
        self.refresh_badge()

    # ---- helpers
    def refresh_badge(self):
        s = self.win.settings
        try:
            b = get_backend(s.backend, s)
            draft = s.backend == "forkop" and any(U.template_status(b.template_text(k)) != "verified" for k in ("link",))
        except Exception:
            draft = False
        self.badge.setVisible(draft)

    def toggle_adv(self):
        show = not self.adv.isVisible()
        self.adv.setVisible(show)
        self.adv_toggle.setText(("▾ " if show else "▸ ") + t("ui.advanced"))

    def toggle_log(self):
        show = not self.log.isVisible()
        self.log.setVisible(show)
        self.log_toggle.setText(("▾ " if show else "▸ ") + t("ui.log"))

    def pick_fw(self):
        path, _ = QFileDialog.getOpenFileName(self, t("ui.firmware"))
        if path:
            self.fw.setText(path)

    def reset_steps(self):
        for i, name in enumerate(STAGES):
            self.set_step(name, "pending")
        self.result.setText("")
        self.open_btn.hide()
        self.stage_started.clear()

    def set_step(self, name: str, state: str, detail: str = ""):
        i = STAGES.index(name)
        glyph, tone = self.GLYPH[state]
        secs = ""
        if state == "run":
            self.stage_started[name] = time.monotonic()
        elif name in self.stage_started:
            secs = f"   {int(time.monotonic() - self.stage_started[name])}s"
        text = f"{glyph}   {t('st.' + name)}{secs}"
        if detail and state == "done":
            text += f"\n      {detail[:90]}"
        item = self.steps.item(i)
        item.setText(text)
        item.setForeground(QBrush(QColor(TOKENS[self.win.mode][tone])))

    def tick(self):
        self.total.setText(f"{int(time.monotonic() - self.t_start) // 60}:{int(time.monotonic() - self.t_start) % 60:02d}")

    # ---- servers
    def load_servers(self):
        text = self.source.toPlainText().strip()
        self.load_btn.setEnabled(False)
        w = CallWorker(lambda: links.resolve_source(text))
        w.done.connect(self.servers_loaded)
        w.failed.connect(lambda m: (self.load_btn.setEnabled(True), message(self, m, True)))
        self._keep(w)

    def servers_loaded(self, src):
        self.load_btn.setEnabled(True)
        self.server.clear()
        self.server.addItem(t("ui.server_auto"), "")
        for s in src.servers:
            self.server.addItem(s.label, s.raw)
        if not src.servers:
            self.server.setItemText(0, t("ui.no_servers"))

    def _keep(self, worker):
        self.win.keep(worker)
        worker.start()

    # ---- run
    def start_job(self):
        picked = self.server.currentData() or ""
        p = JobParams(source=self.source.toPlainText().strip(), server_mode="manual" if picked else "auto", picked_link=picked,
                      ssid=self.ssid.text().strip(), wifi_password=self.wpw.text(), root_password=self.rootpw.text(),
                      host=self.host.text().strip(), model=self.model.currentData(), client=self.client.text().strip(),
                      firmware_path=self.fw.text().strip(), secrets_passphrase=self.win.passphrase())
        rt = self.win.runtime
        job = Job(self.win.settings, p, rt.factory(), rt.hooks())
        self.reset_steps()
        self.log.clear()
        self.worker = JobWorker(job)
        self.worker.log.connect(self.log.appendPlainText)
        self.worker.stage.connect(self.set_step)
        self.worker.result.connect(self.finish_job)
        self.t_start = time.monotonic()
        self.timer.start(500)
        self.start.setEnabled(False)
        self.stop.setEnabled(True)
        self.worker.start()

    def stop_job(self):
        if self.worker:
            self.worker.cancel()
            self.stop.setEnabled(False)

    def finish_job(self, res: dict):
        self.timer.stop()
        self.tick()
        self.start.setEnabled(True)
        self.stop.setEnabled(False)
        job = self.worker.job
        key = {"ok": "ui.result_ok", "warn": "ui.result_warn"}.get(res["status"], "ui.result_fail")
        text = t(key)
        if res.get("error"):
            text += f"\n{res['error']['msg']}" + (f"\n→ {res['error']['hint']}" if res["error"]["hint"] else "")
        for w in job.warnings:
            text += f"\n⚠ {w}"
        self.result.setText(text)
        if res["status"] in ("ok", "warn") and getattr(job, "report_dir", None):
            self.report_dir = str(job.report_dir)
            self.open_btn.show()

    def open_folder(self):
        if self.report_dir:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.report_dir))


# ----------------------------------------------------------------- maintenance page
class DomainsDialog(QDialog):
    def __init__(self, parent, settings: Settings, current: list):
        super().__init__(parent)
        self.setWindowTitle(t("ui.exclusions"))
        self.resize(480, 560)
        lay = QVBoxLayout(self)
        lay.addWidget(label(t("ui.edit_domains_hint"), "muted"))
        self.edit = QPlainTextEdit("\n".join(current))
        lay.addWidget(self.edit, 1)
        row = QHBoxLayout()
        self.preset = QComboBox()
        self.preset.addItems(exclusions.list_presets(settings))
        load = QPushButton(t("ui.load_preset"))
        load.clicked.connect(lambda: self.edit.setPlainText("\n".join(exclusions.load_preset(self.preset.currentText(), settings))))
        row.addWidget(self.preset, 1)
        row.addWidget(load)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def domains(self) -> list:
        return exclusions.parse_domains(self.edit.toPlainText())[0]


class VpnDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(t("ui.change_vpn"))
        self.resize(520, 260)
        lay = QVBoxLayout(self)
        self.source = QPlainTextEdit()
        self.source.setPlaceholderText(t("ui.source_ph"))
        lay.addWidget(self.source)
        self.server = QComboBox()
        self.server.addItem(t("ui.server_auto"), "")
        load = QPushButton(t("ui.load_servers"))
        load.clicked.connect(self.load)
        lay.addWidget(load)
        lay.addWidget(self.server)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def load(self):
        try:
            src = links.resolve_source(self.source.toPlainText().strip())
        except ValueError as exc:
            message(self, str(exc), True)
            return
        self.server.clear()
        self.server.addItem(t("ui.server_auto"), "")
        for s in src.servers:
            self.server.addItem(s.label, s.raw)


class WifiDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(t("ui.wifi"))
        lay = QVBoxLayout(self)
        self.ssid = QLineEdit()
        self.pw = QLineEdit()
        lay.addWidget(field(t("ui.ssid"), self.ssid))
        lay.addWidget(field(t("ui.wifipw"), self.pw))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


class MaintenancePage(QWidget):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.bus = LogBus()
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(14)
        root.addWidget(label(t("ui.maint"), "h1"))
        c1, l1 = card()
        row = QHBoxLayout()
        self.host = QLineEdit()
        self.host.setPlaceholderText(t("ui.host"))
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw.setPlaceholderText(t("ui.rootpw"))
        self.btn_status = QPushButton(t("ui.connect"))
        self.btn_status.setObjectName("primary")
        self.btn_status.clicked.connect(self.show_status)
        row.addWidget(self.host, 1)
        row.addWidget(self.pw, 1)
        row.addWidget(self.btn_status)
        l1.addLayout(row)
        self.status = label("", "muted")
        l1.addWidget(self.status)
        root.addWidget(c1)
        c2, l2 = card()
        self.ops = []
        for key, fn in (("ui.change_vpn", self.op_vpn), ("ui.exclusions", self.op_exclusions), ("ui.wifi", self.op_wifi),
                        ("ui.update", self.op_update), ("ui.migrate", self.op_migrate)):
            b = QPushButton(t(key))
            b.clicked.connect(fn)
            l2.addWidget(b)
            self.ops.append(b)
        root.addWidget(c2)
        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        root.addWidget(self.log, 1)
        self.bus.line.connect(self.log.appendPlainText)

    def conn(self):
        return self.host.text().strip(), [self.pw.text()]

    def session(self) -> Session:
        host, pws = self.conn()
        rt = self.win.runtime
        return Session(self.win.settings, rt.factory(), host, pws, log=self.bus.line.emit)

    def run_op(self, title: str, fn, done=None):
        for b in self.ops + [self.btn_status]:
            b.setEnabled(False)
        self.bus.line.emit(f"▶ {title}")

        def job():
            with self.session() as m:
                return fn(m)

        w = CallWorker(job)

        def finish(ok, payload):
            for b in self.ops + [self.btn_status]:
                b.setEnabled(True)
            if ok:
                self.bus.line.emit("✓ " + t("done"))
                if done:
                    done(payload)
            else:
                self.bus.line.emit("✗ " + payload)
                message(self, payload, True)

        w.done.connect(lambda r: finish(True, r))
        w.failed.connect(lambda m: finish(False, m))
        self.win.keep(w)
        w.start()

    def show_status(self):
        def show(st):
            self.status.setText("\n".join(f"{k}: {v}" for k, v in st.items() if v not in (None, "")))
        self.run_op(t("ui.status"), lambda m: m.status(), show)

    def op_vpn(self):
        dlg = VpnDialog(self)
        if dlg.exec():
            src, picked = dlg.source.toPlainText().strip(), dlg.server.currentData() or ""
            self.run_op(t("ui.change_vpn"), lambda m: m.set_vpn(src, picked))

    def op_exclusions(self):
        def open_dialog(current):
            dlg = DomainsDialog(self, self.win.settings, current)
            if dlg.exec():
                new = dlg.domains()
                self.run_op(t("ui.exclusions"), lambda m: m.set_exclusions(new))
        self.run_op(t("ui.exclusions"), lambda m: m.get_domains(), open_dialog)

    def op_wifi(self):
        dlg = WifiDialog(self)
        if dlg.exec():
            ssid, pw = dlg.ssid.text().strip(), dlg.pw.text()
            self.run_op(t("ui.wifi"), lambda m: m.set_wifi(ssid, pw))

    def op_update(self):
        self.run_op(t("ui.update"), lambda m: m.update_backend())

    def op_migrate(self):
        if QMessageBox.question(self, "RouterForge", t("ui.migrate") + "?") == QMessageBox.Yes:
            self.run_op(t("ui.migrate"), lambda m: m.migrate_podkop_to_forkop())


# ----------------------------------------------------------------- snapshots page
class SnapshotsPage(QWidget):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.snaps: list = []
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(14)
        head = QHBoxLayout()
        head.addWidget(label(t("ui.snaps"), "h1"))
        head.addStretch(1)
        refresh = QPushButton(t("ui.refresh"))
        refresh.clicked.connect(self.reload)
        head.addWidget(refresh)
        root.addLayout(head)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Snapshot", "Reason", "Router", "Files"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        root.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.b_cfg = QPushButton(t("ui.restore_cfg"))
        self.b_cfg.clicked.connect(lambda: self.restore(False))
        self.b_full = QPushButton(t("ui.restore_full"))
        self.b_full.setObjectName("danger")
        self.b_full.clicked.connect(lambda: self.restore(True))
        row.addWidget(self.b_cfg)
        row.addWidget(self.b_full)
        row.addStretch(1)
        root.addLayout(row)
        root.addWidget(label(t("ui.maint") + ": " + t("ui.host") + " / " + t("ui.rootpw"), "muted"))

    def reload(self):
        self.snaps = list_snapshots(self.win.settings.root)
        self.table.setRowCount(len(self.snaps))
        for i, s in enumerate(self.snaps):
            r = s.manifest.get("router", {})
            cells = (s.name, s.reason, r.get("MODEL") or r.get("BOARD", ""), ", ".join(sorted(s.files)))
            for j, txt in enumerate(cells):
                self.table.setItem(i, j, QTableWidgetItem(txt))

    def restore(self, full: bool):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        snap = self.snaps[rows[0].row()]
        if QMessageBox.question(self, "RouterForge", f"{t('ui.confirm_restore')}\n{snap.name}") != QMessageBox.Yes:
            return
        self.win.maintenance.run_op(t("ui.snaps"), lambda m: m.rollback(snap, full=full))


# ----------------------------------------------------------------- settings page
class SettingsPage(QWidget):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        s = win.settings
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 22)
        root.addWidget(label(t("ui.settings"), "h1"))
        c, lay = card()
        self.lang = QComboBox()
        for code, name in (("auto", "Auto"), ("ru", "Русский"), ("en", "English")):
            self.lang.addItem(name, code)
        self.theme = QComboBox()
        for code, name in (("auto", "Auto"), ("dark", "Dark"), ("light", "Light")):
            self.theme.addItem(name, code)
        self.country = QComboBox()
        for code, info in sorted(countries().items(), key=lambda kv: kv[1]["name"]):
            self.country.addItem(f"{info['name']} ({code})", code)
        self.tz = QComboBox()
        self.tz.addItems(sorted(timezones()))
        self.preset = QComboBox()
        self.preset.addItem("-", "")
        for p in exclusions.list_presets(s):
            self.preset.addItem(p, p)
        self.backend = QComboBox()
        self.backend.addItem("Forkop", "forkop")
        self.backend.addItem("Podkop (legacy)", "podkop")
        self.lan = QLineEdit(s.lan_ip)
        self.encrypt = QCheckBox(t("ui.encrypt"))
        self.pass_edit = QLineEdit()
        self.pass_edit.setEchoMode(QLineEdit.Password)
        self.pass_edit.setPlaceholderText(t("ui.passphrase"))
        self.brand = QLineEdit(s.brand_name)
        self.contact = QLineEdit(s.brand_contact)
        for title, w in (("ui.language", self.lang), ("ui.theme", self.theme), ("ui.country", self.country), ("ui.timezone", self.tz),
                         ("ui.preset", self.preset), ("ui.backend", self.backend), ("ui.lan", self.lan)):
            lay.addWidget(field(t(title), w))
        lay.addWidget(self.encrypt)
        lay.addWidget(self.pass_edit)
        lay.addWidget(field(t("ui.brand"), self.brand))
        lay.addWidget(field(t("ui.contact"), self.contact))
        self.country.currentIndexChanged.connect(self.country_changed)
        save = QPushButton(t("ui.save"))
        save.setObjectName("primary")
        save.clicked.connect(self.save)
        lay.addWidget(save)
        lay.addWidget(label(t("ui.restart_needed"), "muted"))
        root.addWidget(c)
        root.addStretch(1)
        self.load(s)

    def _select(self, combo: QComboBox, data):
        i = combo.findData(data)
        if i >= 0:
            combo.setCurrentIndex(i)

    def load(self, s: Settings):
        self._select(self.lang, s.language)
        self._select(self.theme, s.theme)
        self._select(self.country, s.country)
        self.tz.setCurrentText(s.timezone)
        self._select(self.preset, s.exclusion_preset)
        self._select(self.backend, s.backend)
        self.encrypt.setChecked(s.encrypt_secrets)

    def country_changed(self):
        info = countries().get(self.country.currentData())
        if info:
            self.tz.setCurrentText(info["tz"])
            self._select(self.preset, info.get("preset", ""))

    def save(self):
        s = self.win.settings
        s.language, s.theme = self.lang.currentData(), self.theme.currentData()
        s.country, s.timezone = self.country.currentData(), self.tz.currentText()
        s.exclusion_preset, s.backend = self.preset.currentData(), self.backend.currentData()
        s.lan_ip, s.encrypt_secrets = self.lan.text().strip(), self.encrypt.isChecked()
        s.brand_name, s.brand_contact = self.brand.text().strip(), self.contact.text().strip()
        self.win.set_passphrase(self.pass_edit.text())
        errs = s.validate()
        if errs:
            message(self, "\n".join(errs), True)
            return
        s.save()
        self.win.setup.refresh_badge()
        message(self, t("ui.saved"))


# ----------------------------------------------------------------- main window
class MainWindow(QMainWindow):
    def __init__(self, settings: Settings, runtime: Runtime, mode: str):
        super().__init__()
        self.settings, self.runtime, self.mode = settings, runtime, mode
        self._keep: list = []
        self._passphrase = ""
        self.setWindowTitle(f"RouterForge {__version__}" + ("  [demo]" if runtime.demo else ""))
        self.resize(1080, 720)
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(210)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 12)
        sl.setSpacing(0)
        sl.addWidget(label("RouterForge", "brand"))
        self.stack = QStackedWidget()
        self.setup = SetupPage(self)
        self.maintenance = MaintenancePage(self)
        self.snapshots = SnapshotsPage(self)
        self.prefs = SettingsPage(self)
        group = QButtonGroup(self)
        group.setExclusive(True)
        for i, (key, page) in enumerate((("ui.setup", self.setup), ("ui.maint", self.maintenance), ("ui.snaps", self.snapshots),
                                         ("ui.settings", self.prefs))):
            b = QPushButton(t(key))
            b.setObjectName("nav")
            b.setCheckable(True)
            group.addButton(b, i)
            sl.addWidget(b)
            self.stack.addWidget(page)
        group.button(0).setChecked(True)
        group.idClicked.connect(self.switch)
        sl.addStretch(1)
        ver = label(f"v{__version__}", "muted")
        ver.setContentsMargins(16, 0, 0, 0)
        sl.addWidget(ver)
        lay.addWidget(side)
        lay.addWidget(self.stack, 1)

    def switch(self, i: int):
        self.stack.setCurrentIndex(i)
        if i == 2:
            self.snapshots.reload()

    def keep(self, worker):
        """Hold a reference to a running QThread so it is not garbage-collected mid-run."""
        self._keep = [w for w in self._keep if w.isRunning()] + [worker]

    def passphrase(self) -> str:
        return self._passphrase if self.settings.encrypt_secrets else ""

    def set_passphrase(self, value: str):
        self._passphrase = value


def main(demo: bool = False) -> int:
    settings = Settings.load()
    set_language(settings.lang)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    pal = app.palette().window().color().lightness()
    mode = resolve(settings.theme, pal < 128)
    app.setStyleSheet(qss(mode))
    win = MainWindow(settings, Runtime(demo or "--demo" in sys.argv), mode)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
