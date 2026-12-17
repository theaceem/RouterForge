"""RouterForge GUI (PySide6). All logic lives in the core; this file only wires widgets to it.

Language and theme switch live: every page registers its texts with `bind()`, so `retranslate()` refreshes
the whole window without a restart, and the theme is a style sheet that can be re-applied at any time."""
from __future__ import annotations

import sys
import time
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QStackedWidget,
                               QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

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
from .theme import TOKENS, apply_theme, resolve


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
def repolish(w: QWidget):
    w.style().unpolish(w)
    w.style().polish(w)


def prop(w: QWidget, **kw):
    """Set dynamic properties the style sheet keys on (tone=..., state=...) and refresh the look."""
    for k, v in kw.items():
        w.setProperty(k, v)
    repolish(w)


def label(text: str = "", name: str = "", wrap: bool = True) -> QLabel:
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


def card() -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(20, 18, 20, 18)
    lay.setSpacing(12)
    return f, lay


def hline() -> QFrame:
    f = QFrame()
    f.setObjectName("hline")
    f.setFrameShape(QFrame.NoFrame)
    return f


def flat_scroll(inner: QWidget) -> QScrollArea:
    sa = QScrollArea()
    sa.setObjectName("flat")
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.NoFrame)
    sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    sa.setWidget(inner)
    return sa


def message(parent, text: str, error: bool = False):
    (QMessageBox.warning if error else QMessageBox.information)(parent, "RouterForge", text)


class Page(QWidget):
    """A page whose texts are registered with bind() so they can be re-rendered when the language changes."""

    def __init__(self):
        super().__init__()
        self._binds: list = []

    def bind(self, fn):
        self._binds.append(fn)
        fn()

    def txt(self, widget, key: str, setter: str = "setText", **kw):
        self.bind(lambda: getattr(widget, setter)(t(key, **kw)))
        return widget

    def retranslate(self):
        for fn in self._binds:
            fn()

    # building blocks that follow the language
    def title(self, key: str) -> QLabel:
        return self.txt(label("", "sectionTitle", False), key)

    def field(self, key: str, widget: QWidget) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)
        lay.addWidget(self.txt(label("", "muted", False), key))
        lay.addWidget(widget)
        return w

    def header(self, title_key: str, sub_key: str, right: QWidget | None = None) -> QHBoxLayout:
        row = QHBoxLayout()
        col = QVBoxLayout()
        col.setSpacing(3)
        col.addWidget(self.txt(label("", "h1", False), title_key))
        col.addWidget(self.txt(label("", "subtitle", False), sub_key))
        row.addLayout(col, 1)
        if right is not None:
            row.addWidget(right, 0, Qt.AlignTop)
        return row


def dlg_field(key: str, widget: QWidget) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(5)
    lay.addWidget(label(t(key), "muted", False))
    lay.addWidget(widget)
    return w




# ----------------------------------------------------------------- dashboard / diagnostics
class DashboardPage(Page):
    """Plain-language entry point; actions lead to the existing, fully wired workflows."""
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self._refreshing = False
        self._connected = False
        self._connection_revision = 0
        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.refresh)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(14)
        root.addLayout(self.header("ui.home", "ui.home_sub"))

        router, router_layout = card()
        router_layout.addWidget(self.title("ui.current_router"))
        self.router_state = label(t("ui.dashboard_hint"), "subtitle")
        router_layout.addWidget(self.router_state)
        connection = QHBoxLayout()
        self.host = QLineEdit()
        self.txt(self.host, "ui.host", "setPlaceholderText")
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.txt(self.pw, "ui.rootpw", "setPlaceholderText")
        self.refresh_btn = QPushButton()
        self.txt(self.refresh_btn, "ui.connect")
        self.refresh_btn.clicked.connect(self.refresh)
        self.host.returnPressed.connect(self.refresh)
        self.pw.returnPressed.connect(self.refresh)
        self.host.textEdited.connect(self.invalidate_connection)
        self.pw.textEdited.connect(self.invalidate_connection)
        connection.addWidget(self.host, 1)
        connection.addWidget(self.pw, 1)
        connection.addWidget(self.refresh_btn)
        router_layout.addLayout(connection)
        root.addWidget(router)

        columns = QHBoxLayout()
        columns.setSpacing(16)
        servers, servers_layout = card()
        servers_layout.addWidget(self.title("ui.home_servers"))
        servers_layout.addWidget(self.txt(label("", "subtitle"), "ui.home_servers_hint"))
        self.change_btn = QPushButton()
        self.change_btn.setObjectName("primary")
        self.txt(self.change_btn, "ui.change_from_router")
        self.change_btn.clicked.connect(self.change_from_router)
        servers_layout.addWidget(self.change_btn, 0, Qt.AlignLeft)
        self.subscription_btn = QPushButton()
        self.txt(self.subscription_btn, "ui.home_change_subscription")
        self.subscription_btn.clicked.connect(
            lambda: self.open_maintenance_action(self.win.maintenance.op_vpn))
        servers_layout.addWidget(self.subscription_btn, 0, Qt.AlignLeft)
        self.exclusions_btn = QPushButton()
        self.txt(self.exclusions_btn, "ui.exclusions")
        self.exclusions_btn.clicked.connect(
            lambda: self.open_maintenance_action(self.win.maintenance.op_exclusions))
        servers_layout.addWidget(self.exclusions_btn, 0, Qt.AlignLeft)
        self.sections_btn = QPushButton()
        self.txt(self.sections_btn, "ui.section_pause")
        self.sections_btn.clicked.connect(
            lambda: self.open_maintenance_action(self.win.maintenance.op_section_pause))
        servers_layout.addWidget(self.sections_btn, 0, Qt.AlignLeft)
        servers_layout.addStretch(1)
        columns.addWidget(servers, 5)

        right = QVBoxLayout()
        right.setSpacing(14)
        subscription, subscription_layout = card()
        subscription_layout.addWidget(self.title("ui.home_subscription"))
        self.update_btn = QPushButton()
        self.txt(self.update_btn, "ui.update_subscription")
        self.update_btn.clicked.connect(self.update_subscriptions)
        self.update_btn.setEnabled(False)
        subscription_layout.addWidget(self.update_btn)
        self.schedule_btn = QPushButton()
        self.txt(self.schedule_btn, "ui.home_schedule")
        self.schedule_btn.setEnabled(False)
        self.schedule_btn.clicked.connect(self.configure_schedule)
        subscription_layout.addWidget(self.schedule_btn)
        right.addWidget(subscription)

        quick, quick_layout = card()
        quick_layout.addWidget(self.title("ui.quick_actions"))
        self.setup_btn = QPushButton()
        self.txt(self.setup_btn, "ui.setup")
        self.setup_btn.clicked.connect(lambda: self.win.switch(1))
        self.maint_btn = QPushButton()
        self.txt(self.maint_btn, "ui.maint")
        self.maint_btn.clicked.connect(lambda: self.win.switch(2))
        self.diag_btn = QPushButton()
        self.txt(self.diag_btn, "ui.diagnostics")
        self.diag_btn.clicked.connect(lambda: self.win.switch(5))
        for button in (self.setup_btn, self.maint_btn, self.diag_btn):
            quick_layout.addWidget(button)
        right.addWidget(quick)
        right.addStretch(1)
        columns.addLayout(right, 3)
        root.addLayout(columns)
        root.addStretch(1)

    def invalidate_connection(self, *_):
        self._connection_revision += 1
        self._connected = False
        self.refresh_timer.stop()
        self.update_btn.setEnabled(False)
        self.schedule_btn.setEnabled(False)
        self.router_state.setText(t("ui.dashboard_hint"))

    def open_maintenance_action(self, action):
        host, password = self.host.text().strip(), self.pw.text()
        if self._refreshing or not self._connected or not host or not password:
            message(self, t("ui.need_connect_first"), True)
            return
        action(origin=self, connection=(host, [password]), expected_rid=self._router_id)

    def apply_refresh_interval(self):
        values = {"off": 0, "15s": 15000, "30s": 30000, "1m": 60000, "5m": 300000}
        interval = values.get(self.win.settings.dashboard_refresh_interval, 0)
        if interval and self._connected:
            self.refresh_timer.start(interval)
        else:
            self.refresh_timer.stop()

    def refresh(self):
        host, password = self.host.text().strip(), self.pw.text()
        if not host and not password:
            return
        if self._refreshing:
            return
        revision = self._connection_revision
        self._refreshing = True
        self.refresh_btn.setEnabled(False)
        def job():
            with Session(self.win.settings, self.win.runtime.factory(), host, [password]) as session:
                return dict(session.status(), router_id=session.rid)
        worker = CallWorker(job)
        def done(st):
            self._refreshing = False
            self.refresh_btn.setEnabled(True)
            if revision != self._connection_revision:
                return
            self._connected = True
            self.router_state.setText(" · ".join([
                str(st.get("model") or st.get("board") or "—"),
                str(st.get("host") or "—"),
                str(st.get("openwrt") or "—"),
                str(st.get("backend") or "—"),
                t("ui.svc_on" if st.get("service_running") else "ui.svc_off") if st.get("backend") else "—",
            ]))
            self.host.setText(st.get("host") or host)
            self.apply_refresh_interval()
            self._router_id = st["router_id"]
            self.schedule_btn.setEnabled(st.get("backend") == "forkop")
            self.update_btn.setEnabled(st.get("backend") == "forkop")
            for page in (self.win.maintenance, self.win.diagnostics):
                page.host.setText(st.get("host") or host)
                page.pw.setText(password)
        def failed(err):
            self._refreshing = False
            self.refresh_btn.setEnabled(True)
            if revision != self._connection_revision:
                return
            self._connected = False
            self.schedule_btn.setEnabled(False)
            self.refresh_timer.stop()
            self.update_btn.setEnabled(False)
            self.router_state.setText(err)
        worker.done.connect(done)
        worker.failed.connect(failed)
        self.win.keep(worker)
        worker.start()

    def update_subscriptions(self):
        host, password = self.host.text().strip(), self.pw.text()
        if not host or not password:
            message(self, t("ui.need_connect_first"), True)
            return
        self.update_btn.setEnabled(False)
        def job():
            with Session(self.win.settings, self.win.runtime.factory(), host, [password]) as session:
                if session.host != host:
                    raise StageError("Router address changed")
                return session.update_subscriptions()
        worker = CallWorker(job)
        def done(result):
            self.update_btn.setEnabled(True)
            self.router_state.setText(t("ui.sub_update_result", updated=result["updated"], failed=result["failed"]))
            if result["failed"]:
                message(self, t("ui.sub_update_partial", updated=result["updated"], failed=result["failed"]), True)
            else:
                message(self, t("ui.sub_update_success", updated=result["updated"]))
        def failed(err):
            self.update_btn.setEnabled(True)
            message(self, err, True)
        worker.done.connect(done)
        worker.failed.connect(failed)
        self.win.keep(worker)
        worker.start()

    def configure_schedule(self):
        host, password = self.host.text().strip(), self.pw.text()
        if not self._connected or not host:
            message(self, t("ui.need_connect_first"), True)
            return
        rid = self._router_id
        ru = self.win.settings.lang == "ru"
        dlg = QDialog(self)
        dlg.setWindowTitle("Обновление подписок" if ru else "Subscription schedule")
        layout = QVBoxLayout(dlg)
        layout.addWidget(QLabel("Интервал (служба VPN перезапустится)" if ru else "Interval (VPN service will restart)"))
        interval = QComboBox()
        interval.addItems(["15m", "30m", "1h", "3h", "6h", "12h", "24h"])
        interval.setCurrentText(self.win.settings.subscription_update_interval)
        layout.addWidget(interval)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)
        if not dlg.exec():
            return
        value = interval.currentText()
        self.schedule_btn.setEnabled(False)
        def job():
            with Session(self.win.settings, self.win.runtime.factory(), host, [password]) as session:
                if session.host != host or session.rid != rid:
                    raise StageError("Router identity changed")
                return session.set_subscription_schedule(value)
        def done(count):
            self.schedule_btn.setEnabled(True)
            message(self, f"Подписок настроено: {count}" if ru else f"Subscriptions configured: {count}")
            self.refresh()
        def failed(err):
            self.schedule_btn.setEnabled(True)
            message(self, err, True)
        worker = CallWorker(job)
        worker.done.connect(done)
        worker.failed.connect(failed)
        self.win.keep(worker)
        worker.start()

    def change_from_router(self):
        host, password = self.host.text().strip(), self.pw.text()
        if not host or not password or not self._connected:
            message(self, t("ui.need_connect_first"), True)
            return
        self.change_btn.setEnabled(False)
        def job():
            with Session(self.win.settings, self.win.runtime.factory(), host, [password]) as session:
                if session.host != host:
                    raise StageError("Router address changed")
                return session.server_groups(), session.rid
        def failed(err):
            self.change_btn.setEnabled(True)
            message(self, err, True)
        def done(result):
            self.change_btn.setEnabled(True)
            groups, rid = result
            if not groups:
                message(self, "No selectable Forkop groups found", True)
                return
            dlg = QDialog(self)
            dlg.setWindowTitle(t("ui.change_vpn"))
            layout = QVBoxLayout(dlg)
            group = QComboBox()
            group.addItems(list(groups))
            search = QLineEdit()
            search.setPlaceholderText("Search / Поиск")
            servers = QListWidget()
            from ..settings import config_dir
            import json
            favorites_path = config_dir() / "server-favorites.json"
            try:
                saved = json.loads(favorites_path.read_text(encoding="utf-8"))
                if not isinstance(saved, dict):
                    saved = {}
            except (OSError, ValueError):
                saved = {}
            favorite = QPushButton("★ / ☆")
            only_favorites = QCheckBox("Избранное" if self.win.settings.lang == "ru" else "Favorites")
            delays = {}
            ping = QPushButton("Пинг страницы" if self.win.settings.lang == "ru" else "Ping page")
            sort_delay = QCheckBox("По задержке" if self.win.settings.lang == "ru" else "By latency")
            page = 0
            page_size = 50
            prev_page = QPushButton("←")
            next_page = QPushButton("→")
            page_label = QLabel()
            current_label = QLabel()
            def key():
                return json.dumps([rid, group.currentText()], ensure_ascii=False)
            def favorites():
                value = saved.get(key(), [])
                return set(value) if isinstance(value, list) else set()
            def populate():
                previous = servers.currentItem()
                selected = previous.data(Qt.UserRole) if previous else None
                servers.clear()
                data = groups[group.currentText()]
                stars = favorites()
                nonlocal page
                names = [n for n in sorted(data["members"], key=lambda n: (n not in stars, delays.get((group.currentText(), n), float("inf")) if sort_delay.isChecked() and delays.get((group.currentText(), n)) is not None else float("inf"), n.casefold()))
                         if search.text().casefold() in n.casefold() and (not only_favorites.isChecked() or n in stars)]
                pages = max(1, (len(names) + page_size - 1) // page_size)
                page = min(max(0, page), pages - 1)
                page_label.setText(f"{page + 1} / {pages} · {len(names)}")
                prev_page.setEnabled(page > 0)
                next_page.setEnabled(page + 1 < pages)
                current_label.setText(("Текущий: " if self.win.settings.lang == "ru" else "Current: ") + data["current"])
                for name in names[page * page_size:(page + 1) * page_size]:
                    item = QListWidgetItem(("★ " if name in stars else "") + name)
                    latency_key = (group.currentText(), name)
                    if latency_key in delays:
                        delay = delays[latency_key]
                        item.setText(item.text() + (f"  ·  {delay} ms" if delay is not None else "  ·  —"))
                    item.setData(Qt.UserRole, name)
                    servers.addItem(item)
                    if name == (selected or data["current"]):
                        servers.setCurrentItem(item)
            def toggle_favorite():
                item = servers.currentItem()
                if not item:
                    return
                name = item.data(Qt.UserRole)
                stars = favorites()
                stars.symmetric_difference_update({name})
                saved[key()] = sorted(stars)
                try:
                    favorites_path.parent.mkdir(parents=True, exist_ok=True)
                    temp = favorites_path.with_suffix(".tmp")
                    temp.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
                    temp.replace(favorites_path)
                except OSError as exc:
                    message(dlg, str(exc), True)
                populate()
            favorite.clicked.connect(toggle_favorite)
            def reset_page(*_):
                nonlocal page
                page = 0
                servers.clear()
                populate()
            def move_page(delta):
                nonlocal page
                page += delta
                servers.clear()
                populate()
            def ping_page():
                from concurrent.futures import ThreadPoolExecutor
                group_name = group.currentText()
                names = [servers.item(i).data(Qt.UserRole) for i in range(servers.count())]
                if not names:
                    return
                ping.setEnabled(False)
                buttons.button(QDialogButtonBox.Ok).setEnabled(False)
                def measure(name):
                    with Session(self.win.settings, self.win.runtime.factory(), host, [password]) as session:
                        if session.host != host or session.rid != rid:
                            raise StageError("Router identity changed")
                        return session.server_delay(name)
                def job():
                    with ThreadPoolExecutor(max_workers=4) as pool:
                        return dict(zip(names, pool.map(measure, names)))
                def completed(values):
                    delays.update({(group_name, n): v for n, v in values.items()})
                    if not dlg.isVisible():
                        return
                    ping.setEnabled(True)
                    buttons.button(QDialogButtonBox.Ok).setEnabled(True)
                    populate()
                def ping_failed(err):
                    if not dlg.isVisible():
                        return
                    ping.setEnabled(True)
                    buttons.button(QDialogButtonBox.Ok).setEnabled(True)
                    message(dlg, err, True)
                task = CallWorker(job)
                task.done.connect(completed, Qt.QueuedConnection)
                task.failed.connect(ping_failed, Qt.QueuedConnection)
                self.win.keep(task)
                task.start()
            ping.clicked.connect(ping_page)
            sort_delay.toggled.connect(reset_page)
            only_favorites.toggled.connect(reset_page)
            group.currentTextChanged.connect(reset_page)
            search.textChanged.connect(reset_page)
            prev_page.clicked.connect(lambda: move_page(-1))
            next_page.clicked.connect(lambda: move_page(1))
            for widget in (group, current_label, search, only_favorites, sort_delay, servers, favorite, ping):
                layout.addWidget(widget)
            navigation = QHBoxLayout()
            for widget in (prev_page, page_label, next_page):
                navigation.addWidget(widget)
            layout.addLayout(navigation)
            buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            buttons.accepted.connect(dlg.accept)
            buttons.rejected.connect(dlg.reject)
            layout.addWidget(buttons)
            populate()
            dlg.resize(600, 450)
            if not dlg.exec() or not servers.currentItem():
                return
            selected_group, selected_name = group.currentText(), servers.currentItem().data(Qt.UserRole)
            self.change_btn.setEnabled(False)
            def switch():
                with Session(self.win.settings, self.win.runtime.factory(), host, [password]) as session:
                    if session.host != host or session.rid != rid:
                        raise StageError("Router identity changed")
                    session.select_server(selected_group, selected_name)
            def switched(_):
                self.change_btn.setEnabled(True)
                self.refresh()
            task = CallWorker(switch)
            task.done.connect(switched)
            task.failed.connect(failed)
            self.win.keep(task)
            task.start()
        worker = CallWorker(job)
        worker.done.connect(done)
        worker.failed.connect(failed)
        self.win.keep(worker)
        worker.start()


class DiagnosticsPage(Page):
    """Explicit service diagnostics, separated from maintenance operations."""
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(16)
        root.addLayout(self.header("ui.diagnostics", "ui.diagnostics_sub"))
        c, cl = card()
        cl.addWidget(self.title("ui.sec_conn"))
        row = QHBoxLayout()
        self.host = QLineEdit()
        self.txt(self.host, "ui.host", "setPlaceholderText")
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.txt(self.pw, "ui.rootpw", "setPlaceholderText")
        self.check_btn = QPushButton()
        self.check_btn.setObjectName("primary")
        self.txt(self.check_btn, "ui.run_diagnostics")
        self.check_btn.clicked.connect(self.run)
        row.addWidget(self.host, 1)
        row.addWidget(self.pw, 1)
        row.addWidget(self.check_btn)
        cl.addLayout(row)
        self.result = QPlainTextEdit()
        self.result.setObjectName("log")
        self.result.setReadOnly(True)
        self.result.setMinimumHeight(190)
        cl.addWidget(self.result)
        root.addWidget(c)
        root.addStretch(1)

    def run(self):
        self.check_btn.setEnabled(False)
        host = self.host.text().strip()
        passwords = [self.pw.text()]
        def job():
            with Session(self.win.settings, self.win.runtime.factory(), host, passwords) as session:
                return session.status()
        worker = CallWorker(job)
        def done(data):
            self.check_btn.setEnabled(True)
            lines = [
                f"Router: {data.get('model') or data.get('board') or '—'}",
                f"OpenWrt: {data.get('openwrt') or '—'}",
                f"Backend: {data.get('backend') or 'not detected'}",
                f"Host: {data.get('host') or '—'}",
                f"Service: {'RUNNING' if data.get('service_running') else ('STOPPED' if data.get('backend') else 'UNKNOWN')}",
                f"Version: {data.get('version') or '—'}",
            ]
            self.result.setPlainText("\n".join(lines))
            self.win.dashboard.router_state.setText(
                f"{data.get('model') or data.get('board') or 'Router'} · "
                f"{data.get('host') or '—'} · "
                f"{'RUNNING' if data.get('service_running') else ('STOPPED' if data.get('backend') else 'UNKNOWN')}"
            )
        def failed(err):
            self.check_btn.setEnabled(True)
            self.result.setPlainText("DIAGNOSTIC FAILED\n" + err)
        worker.done.connect(done)
        worker.failed.connect(failed)
        self.win.keep(worker)
        worker.start()


# ----------------------------------------------------------------- setup page
class StepRow(QFrame):
    """One stage of the setup: status mark, name, optional detail line, elapsed time."""

    def __init__(self, name: str):
        super().__init__()
        self.setObjectName("stepRow")
        self.name = name
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 8)
        lay.setSpacing(12)
        self.mark = QLabel()
        self.mark.setObjectName("stepMark")
        self.mark.setAlignment(Qt.AlignCenter)
        self.mark.setFixedSize(22, 22)
        mid = QVBoxLayout()
        mid.setSpacing(1)
        self.title = QLabel()
        self.title.setObjectName("stepName")
        self.sub = QLabel()
        self.sub.setObjectName("stepSub")
        self.sub.setWordWrap(True)
        mid.addWidget(self.title)
        mid.addWidget(self.sub)
        self.time = QLabel()
        self.time.setObjectName("stepTime")
        lay.addWidget(self.mark, 0, Qt.AlignTop)
        lay.addLayout(mid, 1)
        lay.addWidget(self.time, 0, Qt.AlignTop)
        self.state = "pending"
        self.retranslate()
        self.set_state("pending")

    def retranslate(self):
        self.title.setText(t("st." + self.name))

    def set_state(self, state: str, secs: str = "", detail: str = ""):
        self.state = state
        self.mark.setText({"pending": "", "run": "●", "done": "✓", "fail": "✕"}.get(state, ""))
        prop(self.mark, state=state)
        prop(self.title, state=state)
        self.time.setText(secs)
        self.sub.setText(detail[:90])
        self.sub.setVisible(bool(detail) and state in ("done", "fail"))


class SetupPage(Page):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.worker = None
        self.servers: list = []
        self.t_start = 0.0
        self.stage_started: dict = {}
        self.report_dir = ""
        self._no_servers = False
        self._res: dict | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(16)
        self.badge = QLabel()
        self.badge.setObjectName("pill")
        prop(self.badge, tone="warn")
        self.txt(self.badge, "ui.experimental")
        root.addLayout(self.header("ui.setup", "ui.setup_sub", self.badge))
        body = QHBoxLayout()
        body.setSpacing(18)
        root.addLayout(body, 1)

        # ---- left: the form (three cards) + the main buttons
        left = QVBoxLayout()
        left.setSpacing(14)
        inner = QWidget()
        il = QVBoxLayout(inner)
        il.setContentsMargins(0, 0, 6, 0)
        il.setSpacing(14)

        c1, l1 = card()
        l1.addWidget(self.title("ui.sec_vpn"))
        self.source = QPlainTextEdit()
        self.txt(self.source, "ui.source_ph", "setPlaceholderText")
        self.source.setFixedHeight(66)
        l1.addWidget(self.field("ui.source", self.source))
        srow = QHBoxLayout()
        srow.setSpacing(8)
        self.server = QComboBox()
        self.server.setMaxVisibleItems(12)
        self.server.addItem("", "")
        self.bind(lambda: self.server.setItemText(0, t("ui.no_servers") if self._no_servers else t("ui.server_auto")))
        self.load_btn = QPushButton()
        self.txt(self.load_btn, "ui.load_servers")
        self.load_btn.clicked.connect(self.load_servers)
        srow.addWidget(self.server, 1)
        srow.addWidget(self.load_btn)
        srow_box = QWidget()
        srow_box.setLayout(srow)
        srow.setContentsMargins(0, 0, 0, 0)
        l1.addWidget(self.field("ui.server", srow_box))
        self.server_picker = ServerPicker(self.server)
        l1.addWidget(self.server_picker)
        il.addWidget(c1)

        c2, l2 = card()
        l2.addWidget(self.title("ui.sec_client"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        self.client = QLineEdit()
        self.ssid = QLineEdit()
        grid.addWidget(self.field("ui.client", self.client), 0, 0)
        grid.addWidget(self.field("ui.ssid", self.ssid), 0, 1)
        l2.addLayout(grid)
        pw_row = QHBoxLayout()
        pw_row.setSpacing(8)
        pw_row.setContentsMargins(0, 0, 0, 0)
        self.wpw = QLineEdit()
        self.wpw.setEchoMode(QLineEdit.Password)
        self.pw_show = QPushButton()
        self.pw_show.setCheckable(True)
        self.pw_show.toggled.connect(self._toggle_pw)
        gen = QPushButton()
        self.txt(gen, "ui.generate")
        gen.clicked.connect(self._generate)
        pw_row.addWidget(self.wpw, 1)
        pw_row.addWidget(self.pw_show)
        pw_row.addWidget(gen)
        pw_box = QWidget()
        pw_box.setLayout(pw_row)
        l2.addWidget(self.field("ui.wifipw", pw_box))
        self.bind(lambda: self.pw_show.setText(t("ui.hide") if self.pw_show.isChecked() else t("ui.shown_password")))
        il.addWidget(c2)

        c3, l3 = card()
        l3.addWidget(self.title("ui.sec_router"))
        self.model = QComboBox()
        self.model.addItem("", "auto")
        for p in PROFILES:
            if p.supported:
                self.model.addItem(p.title, p.key)
        self.bind(lambda: self.model.setItemText(0, t("ui.model_auto")))
        l3.addWidget(self.field("ui.model", self.model))
        self.adv_toggle = QPushButton()
        self.adv_toggle.setObjectName("link")
        self.adv_toggle.setCursor(Qt.PointingHandCursor)
        self.adv_toggle.clicked.connect(self.toggle_adv)
        l3.addWidget(self.adv_toggle)
        self.adv = QWidget()
        al = QVBoxLayout(self.adv)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(12)
        self.host = QLineEdit()
        self.rootpw = QLineEdit()
        self.rootpw.setEchoMode(QLineEdit.Password)
        ag = QGridLayout()
        ag.setHorizontalSpacing(12)
        ag.addWidget(self.field("ui.host", self.host), 0, 0)
        ag.addWidget(self.field("ui.rootpw", self.rootpw), 0, 1)
        al.addLayout(ag)
        self.fw = QLineEdit()
        fw_btn = QPushButton()
        self.txt(fw_btn, "ui.browse")
        fw_btn.clicked.connect(self.pick_fw)
        fw_row = QHBoxLayout()
        fw_row.setContentsMargins(0, 0, 0, 0)
        fw_row.setSpacing(8)
        fw_row.addWidget(self.fw, 1)
        fw_row.addWidget(fw_btn)
        fw_box = QWidget()
        fw_box.setLayout(fw_row)
        al.addWidget(self.field("ui.firmware", fw_box))
        self.adv.setVisible(False)
        self.bind(self._adv_text)
        l3.addWidget(self.adv)
        il.addWidget(c3)
        handout, hl = card()
        hl.addWidget(self.title("ui.sec_handout"))
        self.brand = QLineEdit(win.settings.brand_name)
        self.contact = QLineEdit(win.settings.brand_contact)
        hl.addWidget(self.field("ui.brand", self.brand))
        hl.addWidget(self.field("ui.contact", self.contact))
        save_handout = QPushButton()
        self.txt(save_handout, "ui.save")
        save_handout.clicked.connect(self.save_handout)
        hl.addWidget(save_handout)
        il.addWidget(handout)
        il.addStretch(1)
        left.addWidget(flat_scroll(inner), 1)

        btns = QHBoxLayout()
        self.stop = QPushButton()
        self.stop.setObjectName("danger")
        self.txt(self.stop, "ui.stop")
        self.stop.setEnabled(False)
        self.stop.clicked.connect(self.stop_job)
        self.start = QPushButton()
        self.start.setObjectName("primary")
        self.txt(self.start, "ui.start")
        self.start.clicked.connect(self.start_job)
        btns.addWidget(self.stop)
        btns.addStretch(1)
        btns.addWidget(self.start)
        left.addLayout(btns)
        body.addLayout(left, 5)

        # ---- right: progress
        prog, pl = card()
        top = QHBoxLayout()
        top.addWidget(self.title("ui.sec_progress"))
        top.addStretch(1)
        top.addWidget(self.txt(label("", "muted", False), "ui.total"))
        self.total = label("0:00", "h2", False)
        top.addWidget(self.total)
        pl.addLayout(top)
        self.bar = QProgressBar()
        self.bar.setObjectName("progress")
        self.bar.setTextVisible(False)
        self.bar.setRange(0, len(STAGES))
        pl.addWidget(self.bar)
        self.count = label("", "helper", False)
        pl.addWidget(self.count)
        steps_inner = QWidget()
        sl = QVBoxLayout(steps_inner)
        sl.setContentsMargins(0, 0, 6, 0)
        sl.setSpacing(4)
        self.rows = {name: StepRow(name) for name in STAGES}
        for r in self.rows.values():
            sl.addWidget(r)
        sl.addStretch(1)
        pl.addWidget(flat_scroll(steps_inner), 1)

        self.banner = QFrame()
        self.banner.setObjectName("banner")
        bl = QVBoxLayout(self.banner)
        bl.setContentsMargins(16, 14, 16, 14)
        bl.setSpacing(6)
        self.result = label("", "bannerTitle")
        self.result_detail = label("", "subtitle")
        self.result_detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.open_btn = QPushButton()
        self.txt(self.open_btn, "ui.open_folder")
        self.open_btn.clicked.connect(self.open_folder)
        self.open_btn.hide()
        bl.addWidget(self.result)
        bl.addWidget(self.result_detail)
        bl.addWidget(self.open_btn, 0, Qt.AlignLeft)
        self.banner.hide()
        pl.addWidget(self.banner)

        self.log_toggle = QPushButton()
        self.log_toggle.setObjectName("link")
        self.log_toggle.setCursor(Qt.PointingHandCursor)
        self.log_toggle.clicked.connect(self.toggle_log)
        pl.addWidget(self.log_toggle)
        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(140)
        self.log.hide()
        self.bind(self._log_text)
        pl.addWidget(self.log)
        body.addWidget(prog, 4)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.reset_steps()
        self.refresh_badge()
        self.bind(self._update_count)
        self.bind(self.render_result)

    # ---- language
    def retranslate(self):
        super().retranslate()
        for r in self.rows.values():
            r.retranslate()

    def _adv_text(self):
        self.adv_toggle.setText(("▾ " if self.adv.isVisible() else "▸ ") + t("ui.advanced"))

    def _log_text(self):
        self.log_toggle.setText(("▾ " if self.log.isVisible() else "▸ ") + t("ui.log"))

    # ---- helpers
    def refresh_badge(self):
        s = self.win.settings
        try:
            b = get_backend(s.backend, s)
            draft = s.backend == "forkop" and any(U.template_status(b.template_text(k)) != "verified" for k in ("link",))
        except Exception:
            draft = False
        self.badge.setVisible(draft)

    def _toggle_pw(self, shown: bool):
        self.wpw.setEchoMode(QLineEdit.Normal if shown else QLineEdit.Password)
        self.pw_show.setText(t("ui.hide") if shown else t("ui.shown_password"))

    def _generate(self):
        self.wpw.setText(gen_password(12))
        self.pw_show.setChecked(True)

    def toggle_adv(self):
        self.adv.setVisible(not self.adv.isVisible())
        self._adv_text()

    def toggle_log(self):
        self.log.setVisible(not self.log.isVisible())
        self._log_text()

    def pick_fw(self):
        path, _ = QFileDialog.getOpenFileName(self, t("ui.firmware"))
        if path:
            self.fw.setText(path)

    def _update_count(self):
        done = sum(1 for r in self.rows.values() if r.state == "done")
        self.bar.setValue(done)
        self.count.setText(t("ui.progress", done=done, total=len(STAGES)))

    def reset_steps(self):
        for r in self.rows.values():
            r.set_state("pending")
        self._res = None
        self.banner.hide()
        self.open_btn.hide()
        self.stage_started.clear()
        self._update_count()

    def set_step(self, name: str, state: str, detail: str = ""):
        row = self.rows[name]
        secs = ""
        if state == "run":
            self.stage_started[name] = time.monotonic()
        elif name in self.stage_started:
            secs = f"{int(time.monotonic() - self.stage_started[name])}s"
        row.set_state(state, secs, detail)
        self._update_count()

    def tick(self):
        n = int(time.monotonic() - self.t_start)
        self.total.setText(f"{n // 60}:{n % 60:02d}")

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
        self.servers = list(src.servers)
        self._no_servers = not self.servers
        self.server.blockSignals(True)
        self.server.clear()
        self.server.addItem(t("ui.no_servers") if self._no_servers else t("ui.server_auto"), "")
        for server in self.servers:
            self.server.addItem(server.label, server.raw)
        self.server.blockSignals(False)
        self.server_picker.reset()

    def _keep(self, worker):
        self.win.keep(worker)
        worker.start()

    # ---- run
    def save_handout(self):
        from dataclasses import replace
        settings = self.win.settings
        new = replace(settings, brand_name=self.brand.text().strip(),
                      brand_contact=self.contact.text().strip())
        errors = new.validate()
        if errors:
            message(self, "\n".join(errors), True)
            return False
        try:
            new.save()
        except OSError as exc:
            message(self, str(exc), True)
            return False
        settings.brand_name, settings.brand_contact = new.brand_name, new.brand_contact
        return True

    def start_job(self):
        if not self.save_handout():
            return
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
        self._res = {"status": res["status"], "error": res.get("error"), "warnings": list(job.warnings)}
        if res["status"] in ("ok", "warn") and getattr(job, "report_dir", None):
            self.report_dir = str(job.report_dir)
        self.render_result()

    def render_result(self):
        r = self._res
        if not r:
            return
        tone = {"ok": "ok", "warn": "warn"}.get(r["status"], "fail")
        self.result.setText(t({"ok": "ui.result_ok", "warn": "ui.result_warn"}.get(r["status"], "ui.result_fail")))
        parts = []
        if r.get("error"):
            parts.append(r["error"]["msg"] + (f"\n→ {r['error']['hint']}" if r["error"].get("hint") else ""))
        parts += [f"⚠ {w}" for w in r["warnings"]]
        self.result_detail.setText("\n".join(parts))
        self.result_detail.setVisible(bool(parts))
        prop(self.banner, tone=tone)
        prop(self.result, tone=tone)
        self.open_btn.setVisible(bool(self.report_dir) and r["status"] in ("ok", "warn"))
        self.banner.show()

    def open_folder(self):
        if self.report_dir:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.report_dir))


# ----------------------------------------------------------------- dialogs
def button_box(dlg: QDialog) -> QDialogButtonBox:
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.button(QDialogButtonBox.Ok).setText(t("ui.ok"))
    bb.button(QDialogButtonBox.Ok).setObjectName("primary")
    bb.button(QDialogButtonBox.Cancel).setText(t("ui.cancel"))
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    return bb


def dialog_layout(dlg: QDialog, title: str, sub: str = "") -> QVBoxLayout:
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(24, 22, 24, 20)
    lay.setSpacing(12)
    lay.addWidget(label(title, "h2", False))
    if sub:
        lay.addWidget(label(sub, "subtitle"))
    return lay


class SectionPauseDialog(QDialog):
    def __init__(self, parent, sections):
        super().__init__(parent)
        self.setWindowTitle(t("ui.section_pause"))
        self.setMinimumWidth(440)
        lay = dialog_layout(self, t("ui.section_pause"), t("ui.section_pause_hint"))
        self.section = QComboBox()
        for item in sections:
            name = f"{item.label} ({item.name})" if item.label != item.name else item.name
            self.section.addItem(name, item)
        self.state = label("", "subtitle")
        self.duration = QComboBox()
        for key, seconds in (("hour", 3600), ("five_hours", 18000), ("indefinite", 0)):
            self.duration.addItem(t("ui.pause_" + key), seconds)
        lay.addWidget(self.section)
        lay.addWidget(self.state)
        lay.addWidget(self.duration)
        buttons = button_box(self)
        self.apply = buttons.button(QDialogButtonBox.Ok)
        lay.addWidget(buttons)
        self.section.currentIndexChanged.connect(self.render)
        self.render()

    def render(self):
        item = self.section.currentData()
        self.duration.setVisible(bool(item and item.enabled))
        paused = item is not None and item.deadline is not None
        self.apply.setEnabled(bool(item and (item.enabled or paused)))
        self.apply.setText(t("ui.resume_action" if paused else "ui.pause_action"))
        if item is None:
            status = t("ui.pause_empty")
        elif item.enabled:
            status = t("ui.pause_active")
        elif not paused:
            status = t("ui.pause_disabled")
        elif item.deadline == 0:
            status = t("ui.pause_indefinite")
        elif item.deadline <= time.time():
            status = t("ui.pause_waiting")
        else:
            status = t("ui.pause_deadline", time=time.strftime("%d.%m %H:%M", time.localtime(item.deadline)))
        self.state.setText(status)

    def selection(self):
        item = self.section.currentData()
        return item.name, self.duration.currentData() if item.enabled else None


class DomainsDialog(QDialog):
    def __init__(self, parent, settings: Settings, current: list, section: str = "", exists: bool = True, new_label: str = ""):
        super().__init__(parent)
        self.setWindowTitle(t("ui.exclusions"))
        self.resize(540, 620)
        lay = dialog_layout(self, t("ui.exclusions"), t("ui.edit_domains_hint"))
        if section:
            info = QLabel(t("ui.excl_section", name=section) if exists else t("ui.excl_create", label=new_label, name=section))
            info.setObjectName("pill")
            info.setWordWrap(True)
            prop(info, tone="ok" if exists else "warn")
            lay.addWidget(info)
        self.edit = QPlainTextEdit("\n".join(current))
        lay.addWidget(self.edit, 1)
        self.count = label("", "helper", False)
        lay.addWidget(self.count)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.preset = QComboBox()
        self.preset.addItems(exclusions.list_presets(settings))
        load = QPushButton(t("ui.load_preset"))
        load.clicked.connect(lambda: self.edit.setPlainText("\n".join(exclusions.load_preset(self.preset.currentText(), settings))))
        row.addWidget(self.preset, 1)
        row.addWidget(load)
        lay.addLayout(row)
        lay.addWidget(button_box(self))
        self.edit.textChanged.connect(self._changed)
        self._changed()

    def _changed(self):
        domains, problems = exclusions.parse_domains(self.edit.toPlainText())
        text = t("ui.n_domains", n=len(domains))
        if problems:
            text += "   ·   " + t("ui.n_skipped", n=len(problems))
        self.count.setText(text)

    def domains(self) -> list:
        return exclusions.parse_domains(self.edit.toPlainText())[0]


class ServerPicker(QWidget):
    """Paged, searchable view of the existing server combo; raw links stay in the model."""
    def __init__(self, combo):
        super().__init__()
        self.combo = combo
        self.page = 0
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText(t("ui.search_servers"))
        layout.addWidget(self.search)
        self.grid = QGridLayout()
        layout.addLayout(self.grid)
        row = QHBoxLayout()
        self.prev = QPushButton("‹")
        self.next = QPushButton("›")
        self.counter = QLabel()
        row.addWidget(self.prev)
        row.addWidget(self.counter, 1)
        row.addWidget(self.next)
        layout.addLayout(row)
        self.search.textChanged.connect(self.reset)
        self.prev.clicked.connect(lambda: self.move(-1))
        self.next.clicked.connect(lambda: self.move(1))
        combo.currentIndexChanged.connect(self.render)
        self.render()

    def reset(self, *args):
        self.page = 0
        self.render()

    def move(self, delta):
        self.page += delta
        self.render()

    def render(self, *args):
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        query = self.search.text().casefold()
        indices = [i for i in range(1, self.combo.count())
                   if query in self.combo.itemText(i).casefold()]
        pages = max(1, (len(indices) + 11) // 12)
        self.page = max(0, min(self.page, pages - 1))
        for pos, index in enumerate(indices[self.page * 12:(self.page + 1) * 12]):
            button = QPushButton(self.combo.itemText(index))
            button.setMinimumHeight(42)
            button.setCheckable(True)
            button.setChecked(index == self.combo.currentIndex())
            button.clicked.connect(lambda checked=False, i=index: self.combo.setCurrentIndex(i))
            self.grid.addWidget(button, pos // 3, pos % 3)
        self.counter.setText(f"{self.page + 1} / {pages} · {len(indices)}")
        self.prev.setEnabled(self.page > 0)
        self.next.setEnabled(self.page + 1 < pages)


class VpnDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(t("ui.change_vpn"))
        self.resize(760, 580)
        lay = dialog_layout(self, t("ui.change_vpn"), t("ui.vpn_hint"))
        self.source = QPlainTextEdit()
        self.source.setPlaceholderText(t("ui.source_ph"))
        self.source.setFixedHeight(80)
        lay.addWidget(dlg_field("ui.source", self.source))
        row = QHBoxLayout()
        row.setSpacing(8)
        row.setContentsMargins(0, 0, 0, 0)
        self.server = QComboBox()
        self.server.setMaxVisibleItems(12)
        self.server.addItem(t("ui.server_auto"), "")
        load = QPushButton(t("ui.load_servers"))
        load.clicked.connect(self.load)
        row.addWidget(self.server, 1)
        row.addWidget(load)
        box = QWidget()
        box.setLayout(row)
        lay.addWidget(dlg_field("ui.server", box))
        self.server_picker = ServerPicker(self.server)
        lay.addWidget(self.server_picker)
        lay.addStretch(1)
        buttons = button_box(self)
        apply = buttons.button(QDialogButtonBox.Ok)
        apply.setEnabled(False)
        self.source.textChanged.connect(
            lambda: apply.setEnabled(bool(self.source.toPlainText().strip())))
        lay.addWidget(buttons)

    def load(self):
        try:
            src = links.resolve_source(self.source.toPlainText().strip())
        except ValueError as exc:
            message(self, str(exc), True)
            return
        self.server.blockSignals(True)
        self.server.clear()
        self.server.addItem(t("ui.server_auto"), "")
        for s in src.servers:
            self.server.addItem(s.label, s.raw)
        self.server.blockSignals(False)
        self.server_picker.reset()


class WifiDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(t("ui.wifi"))
        self.resize(460, 260)
        lay = dialog_layout(self, t("ui.wifi"), t("ui.d_wifi"))
        self.ssid = QLineEdit()
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        gen = QPushButton(t("ui.generate"))
        gen.clicked.connect(lambda: (self.pw.setText(gen_password(12)), self.pw.setEchoMode(QLineEdit.Normal)))
        row = QHBoxLayout()
        row.setSpacing(8)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.pw, 1)
        row.addWidget(gen)
        box = QWidget()
        box.setLayout(row)
        lay.addWidget(dlg_field("ui.ssid", self.ssid))
        lay.addWidget(dlg_field("ui.wifipw", box))
        lay.addStretch(1)
        lay.addWidget(button_box(self))


# ----------------------------------------------------------------- maintenance page
class Tile(QPushButton):
    """A big clickable operation: title + one line of what it does."""

    def __init__(self, page: Page, title_key: str, desc_key: str, fn):
        super().__init__()
        self.setObjectName("tile")
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(78)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 13, 16, 13)
        lay.setSpacing(3)
        self.t1 = QLabel()
        self.t1.setObjectName("tileTitle")
        self.t2 = QLabel()
        self.t2.setObjectName("tileDesc")
        self.t2.setWordWrap(True)
        for w in (self.t1, self.t2):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay.addWidget(self.t1)
        lay.addWidget(self.t2)
        lay.addStretch(1)
        self.clicked.connect(fn)
        page.bind(lambda: (self.t1.setText(t(title_key)), self.t2.setText(t(desc_key))))


class MaintenancePage(Page):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.bus = LogBus()
        self._busy = False
        self._status: dict | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(16)
        root.addLayout(self.header("ui.maint", "ui.maint_sub"))

        c1, l1 = card()
        l1.addWidget(self.title("ui.sec_conn"))
        row = QHBoxLayout()
        row.setSpacing(10)
        self.host = QLineEdit()
        self.txt(self.host, "ui.host", "setPlaceholderText")
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.txt(self.pw, "ui.rootpw", "setPlaceholderText")
        self.btn_status = QPushButton()
        self.btn_status.setObjectName("primary")
        self.txt(self.btn_status, "ui.connect")
        self.btn_status.clicked.connect(self.show_status)
        row.addWidget(self.host, 1)
        row.addWidget(self.pw, 1)
        row.addWidget(self.btn_status)
        l1.addLayout(row)
        self.state_box = QWidget()
        sb = QVBoxLayout(self.state_box)
        sb.setContentsMargins(0, 4, 0, 0)
        sb.setSpacing(12)
        sb.addWidget(hline())
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        self.kv: dict = {}
        for i, (key, name) in enumerate((("ui.k_model", "model"), ("ui.k_os", "openwrt"), ("ui.k_vpn", "backend"),
                                         ("ui.k_host", "host"), ("ui.k_service", "service"))):
            cell = QVBoxLayout()
            cell.setSpacing(3)
            cell.addWidget(self.txt(label("", "muted", False), key))
            val = label("", "pill" if name == "service" else "kvValue", False)
            self.kv[name] = val
            cell.addWidget(val, 0, Qt.AlignLeft)
            grid.addLayout(cell, 0, i)
            grid.setColumnStretch(i, 1)
        sb.addLayout(grid)
        self.state_box.hide()
        l1.addWidget(self.state_box)
        root.addWidget(c1)

        root.addWidget(self.title("ui.sec_ops"))
        ops = QGridLayout()
        ops.setHorizontalSpacing(12)
        ops.setVerticalSpacing(12)
        self.ops = []
        for i, (tk, dk, fn) in enumerate((("ui.change_vpn", "ui.d_vpn", self.op_vpn), ("ui.exclusions", "ui.d_excl", self.op_exclusions),
                                          ("ui.wifi", "ui.d_wifi", self.op_wifi), ("ui.update", "ui.d_update", self.op_update),
                                          ("ui.migrate", "ui.d_migrate", self.op_migrate),
                                          ("ui.section_pause", "ui.section_pause_desc", self.op_section_pause))):
            tile = Tile(self, tk, dk, fn)
            ops.addWidget(tile, i // 3, i % 3)
            self.ops.append(tile)
        for col in range(3):
            ops.setColumnStretch(col, 1)
        root.addLayout(ops)

        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(110)
        root.addWidget(self.log, 1)
        self.bus.line.connect(self.log.appendPlainText)
        self.bind(self.render_status)

    def conn(self):
        return self.host.text().strip(), [self.pw.text()]

    def run_op(self, title: str, fn, done=None, *, origin=None, connection=None,
               expected_rid=None, report_success=False):
        if origin is None:
            origin = self
        if self._busy:
            message(origin, t("ui.maintenance_busy"), True)
            return
        host, pws = self.conn() if connection is None else connection
        settings, runtime = self.win.settings, self.win.runtime
        self._busy = True
        for b in self.ops + [self.btn_status]:
            b.setEnabled(False)
        self.bus.line.emit(f"▶ {title}")

        def job():
            with Session(settings, runtime.factory(), host, pws, log=self.bus.line.emit) as m:
                if expected_rid is not None and (m.host != host or m.rid != expected_rid):
                    raise StageError(t("ui.maintenance_router_changed"))
                return fn(m)

        w = CallWorker(job)

        def finish(ok, payload):
            self._busy = False
            for b in self.ops + [self.btn_status]:
                b.setEnabled(True)
            if ok:
                self.bus.line.emit("✓ " + t("done"))
                if done:
                    done(payload)
                if report_success and origin is not self:
                    message(origin, title + ": " + t("done"))
            else:
                self.bus.line.emit("✗ " + payload)
                message(origin, payload, True)

        w.done.connect(lambda r: finish(True, r))
        w.failed.connect(lambda m: finish(False, m))
        self.win.keep(w)
        w.start()

    # ---- state card
    def show_status(self):
        def show(st):
            self._status = st
            self.render_status()
        self.run_op(t("ui.status"), lambda m: m.status(), show)

    def render_status(self):
        st = self._status
        if not st:
            return
        backend = st.get("backend")
        ver = (st.get("version") or "").strip()
        self.kv["model"].setText(str(st.get("model") or st.get("board") or "—"))
        self.kv["openwrt"].setText(str(st.get("openwrt") or "—"))
        self.kv["backend"].setText((backend.capitalize() + (f"  {ver.split(' ')[-1]}" if ver else "")) if backend else "—")
        self.kv["host"].setText(str(st.get("host") or "—"))
        svc = self.kv["service"]
        if backend:
            running = bool(st.get("service_running"))
            svc.setText(t("ui.svc_on" if running else "ui.svc_off"))
            prop(svc, tone="ok" if running else "fail")
        else:
            svc.setText("—")
            prop(svc, tone="")
        self.state_box.show()

    # ---- operations
    def op_vpn(self, *, origin=None, connection=None, expected_rid=None):
        if origin is None:
            origin = self
        if self._busy:
            message(origin, t("ui.maintenance_busy"), True)
            return
        dlg = VpnDialog(origin)
        if dlg.exec():
            src, picked = dlg.source.toPlainText().strip(), dlg.server.currentData() or ""
            if src:
                self.run_op(t("ui.change_vpn"), lambda m: m.set_vpn(src, picked),
                            origin=origin, connection=connection, expected_rid=expected_rid, report_success=True)

    def op_exclusions(self, *, origin=None, connection=None, expected_rid=None):
        if origin is None:
            origin = self
        scope = dict(origin=origin, connection=connection, expected_rid=expected_rid)

        def open_dialog(state):
            dlg = DomainsDialog(origin, self.win.settings, state["domains"], state["section"], state["exists"], state["label"])
            if dlg.exec():
                new = dlg.domains()
                self.run_op(t("ui.exclusions"), lambda m: m.set_exclusions(new), report_success=True, **scope)

        self.run_op(t("ui.exclusions"), lambda m: m.exclusion_state(), open_dialog, **scope)

    def op_section_pause(self, *, origin=None, connection=None, expected_rid=None):
        origin = origin or self
        host, pws = self.conn() if connection is None else connection
        title = t("ui.section_pause")

        def open_dialog(state):
            dlg = SectionPauseDialog(origin, state["sections"])
            if dlg.exec():
                name, seconds = dlg.selection()

                def refresh(_):
                    self.op_section_pause(origin=origin, connection=(state["host"], pws), expected_rid=state["rid"])

                self.run_op(title, lambda m: m.change_section_pause(name, seconds), refresh,
                            origin=origin, connection=(state["host"], pws), expected_rid=state["rid"])

        self.run_op(title, lambda m: m.routing_sections(), open_dialog, origin=origin,
                    connection=(host, pws), expected_rid=expected_rid)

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
class SnapshotsPage(Page):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.snaps: list = []
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(16)
        refresh = QPushButton()
        self.txt(refresh, "ui.refresh")
        refresh.clicked.connect(self.reload)
        root.addLayout(self.header("ui.snaps", "ui.snaps_sub", refresh))
        self.table = QTreeWidget()
        self.table.setColumnCount(4)
        self.bind(lambda: self.table.setHeaderLabels(
            [t("ui.col_snapshot"), t("ui.col_reason"), t("ui.col_router"), t("ui.col_files")]))
        self.table.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.setAlternatingRowColors(True)
        root.addWidget(self.table, 1)
        self.empty = self.txt(label("", "subtitle", False), "ui.snaps_empty")
        self.empty.setAlignment(Qt.AlignCenter)
        root.addWidget(self.empty, 1)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.b_cfg = QPushButton()
        self.txt(self.b_cfg, "ui.restore_cfg")
        self.b_cfg.clicked.connect(lambda: self.restore(False))
        self.b_full = QPushButton()
        self.b_full.setObjectName("danger")
        self.txt(self.b_full, "ui.restore_full")
        self.b_full.clicked.connect(lambda: self.restore(True))
        row.addWidget(self.b_cfg)
        row.addWidget(self.b_full)
        row.addStretch(1)
        root.addLayout(row)
        root.addWidget(self.txt(label("", "helper"), "ui.snap_hint"))
        self.table.itemSelectionChanged.connect(self.selection_changed)
        self.reload()

    def reload(self):
        self.snaps = list_snapshots(self.win.settings.root)
        self.table.clear()
        routers, dates = {}, {}
        for i, snap in enumerate(self.snaps):
            info = snap.manifest.get("router", {})
            rid = snap.manifest.get("router_id") or snap.dir.parent.name
            model = info.get("MODEL") or info.get("BOARD") or rid
            if rid not in routers:
                routers[rid] = QTreeWidgetItem(self.table, [f"{rid} · {model}"])
            day = snap.taken_at[:10] or snap.name[:10]
            key = (rid, day)
            if key not in dates:
                dates[key] = QTreeWidgetItem(routers[rid], [day])
            item = QTreeWidgetItem(dates[key], [snap.name, snap.reason, model, ", ".join(sorted(snap.files))])
            item.setData(0, Qt.UserRole, i)
        has = bool(self.snaps)
        self.table.setVisible(has)
        self.empty.setVisible(not has)
        self.table.expandToDepth(1)
        self.selection_changed()

    def selection_changed(self):
        items = self.table.selectedItems()
        valid = bool(items and items[0].data(0, Qt.UserRole) is not None)
        self.b_cfg.setEnabled(valid)
        self.b_full.setEnabled(valid)

    def restore(self, full: bool):
        items = self.table.selectedItems()
        if not items or items[0].data(0, Qt.UserRole) is None:
            return
        snap = self.snaps[items[0].data(0, Qt.UserRole)]
        if QMessageBox.question(self, "RouterForge", f"{t('ui.confirm_restore')}\n{snap.name}") != QMessageBox.Yes:
            return
        self.win.maintenance.run_op(t("ui.snaps"), lambda m: m.rollback(snap, full=full))


# ----------------------------------------------------------------- settings page
class SettingsPage(Page):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        s = win.settings
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(16)
        root.addLayout(self.header("ui.settings", "ui.settings_sub"))

        self.lang = QComboBox()
        self.lang.addItem("", "auto")
        self.lang.addItem("Русский", "ru")
        self.lang.addItem("English", "en")
        self.theme = QComboBox()
        for code in ("auto", "dark", "light"):
            self.theme.addItem("", code)
        self.bind(self._combo_names)
        self.country = QComboBox()
        for code, info in sorted(countries().items(), key=lambda kv: kv[1]["name"]):
            self.country.addItem(f"{info['name']} ({code})", code)
        self.tz = QComboBox()
        self.tz.addItems(sorted(timezones()))
        self.tz.setMaxVisibleItems(16)
        self.preset = QComboBox()
        self.preset.addItem("-", "")
        for p in exclusions.list_presets(s):
            self.preset.addItem(p, p)
        self.sub_update = QComboBox()
        for value in ("15m", "30m", "1h", "3h", "6h", "12h", "24h"):
            self.sub_update.addItem(value, value)
        self.dashboard_refresh = QComboBox()
        for value in ("off", "15s", "30s", "1m", "5m"):
            self.dashboard_refresh.addItem(value, value)
        self.backend = QComboBox()
        self.backend.addItem("Forkop", "forkop")
        self.backend.addItem("Podkop (legacy)", "podkop")
        self.lan = QLineEdit(s.lan_ip)
        self.encrypt = QCheckBox()
        self.txt(self.encrypt, "ui.encrypt")
        self.pass_edit = QLineEdit()
        self.pass_edit.setEchoMode(QLineEdit.Password)
        self.txt(self.pass_edit, "ui.passphrase", "setPlaceholderText")
        self.encrypt.toggled.connect(self.pass_edit.setVisible)

        inner = QWidget()
        il = QVBoxLayout(inner)
        il.setContentsMargins(0, 0, 6, 0)
        il.setSpacing(14)

        def grid_card(title_key, cells):
            c, cl = card()
            cl.addWidget(self.title(title_key))
            g = QGridLayout()
            g.setHorizontalSpacing(14)
            g.setVerticalSpacing(12)
            g.setColumnStretch(0, 1)
            g.setColumnStretch(1, 1)
            for i, (key, w) in enumerate(cells):
                g.addWidget(self.field(key, w), i // 2, i % 2)
            cl.addLayout(g)
            il.addWidget(c)
            return cl

        grid_card("ui.sec_interface", (("ui.language", self.lang), ("ui.theme", self.theme)))
        router_card = grid_card("ui.sec_router", (("ui.country", self.country), ("ui.timezone", self.tz), ("ui.lan", self.lan),
                                    ("ui.backend", self.backend), ("ui.preset", self.preset), ("ui.sub_update", self.sub_update), ("ui.dashboard_refresh", self.dashboard_refresh)))
        router_card.addWidget(self.txt(label("", "helper"), "ui.forkop_update_note"))
        sec = grid_card("ui.sec_security", ())
        sec.addWidget(self.encrypt)
        sec.addWidget(self.pass_edit)
        il.addStretch(1)
        root.addWidget(flat_scroll(inner), 1)

        bar = QHBoxLayout()
        bar.addStretch(1)
        self.saved = QLabel()
        self.saved.setObjectName("pill")
        prop(self.saved, tone="ok")
        self.txt(self.saved, "ui.applied")
        self.saved.hide()
        save = QPushButton()
        save.setObjectName("primary")
        self.txt(save, "ui.save")
        save.clicked.connect(self.save)
        bar.addWidget(self.saved)
        bar.addSpacing(12)
        bar.addWidget(save)
        root.addLayout(bar)

        self.country.currentIndexChanged.connect(self.country_changed)
        self.backend.currentIndexChanged.connect(self.backend_changed)
        self.load(s)

    def _combo_names(self):
        self.lang.setItemText(self.lang.findData("auto"), t("ui.auto"))
        for code, key in (("auto", "ui.auto"), ("dark", "ui.dark"), ("light", "ui.light")):
            self.theme.setItemText(self.theme.findData(code), t(key))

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
        self._select(self.sub_update, s.subscription_update_interval)
        self._select(self.dashboard_refresh, s.dashboard_refresh_interval)
        self.backend_changed()
        self.encrypt.setChecked(s.encrypt_secrets)
        self.pass_edit.setVisible(s.encrypt_secrets)

    def backend_changed(self):
        is_forkop = self.backend.currentData() == "forkop"
        self.sub_update.setEnabled(is_forkop)

    def country_changed(self):
        info = countries().get(self.country.currentData())
        if info:
            self.tz.setCurrentText(info["tz"])
            self._select(self.preset, info.get("preset", ""))

    def save(self):
        from dataclasses import fields, replace
        s = self.win.settings
        new = replace(s)                      # validate a copy: a rejected form must not change the live settings
        new.language, new.theme = self.lang.currentData(), self.theme.currentData()
        new.country, new.timezone = self.country.currentData(), self.tz.currentText()
        new.exclusion_preset, new.backend = self.preset.currentData(), self.backend.currentData()
        new.subscription_update_interval = self.sub_update.currentData()
        new.dashboard_refresh_interval = self.dashboard_refresh.currentData()
        new.lan_ip, new.encrypt_secrets = self.lan.text().strip(), self.encrypt.isChecked()
        errs = new.validate()
        if errs:
            message(self, "\n".join(errs), True)
            return
        try:
            new.save()
        except OSError as exc:
            message(self, str(exc), True)
            return
        for f in fields(Settings):
            setattr(s, f.name, getattr(new, f.name))
        self.win.set_passphrase(self.pass_edit.text())
        self.win.apply_appearance()           # language + theme take effect right now, no restart
        self.win.setup.refresh_badge()
        self.win.dashboard.apply_refresh_interval()
        self.saved.show()
        QTimer.singleShot(2500, self.saved.hide)


# ----------------------------------------------------------------- main window
class LogoMark(QWidget):
    """The app mark, painted (no image files): a hexagon with a Wi-Fi signal."""

    def __init__(self, mode: str):
        super().__init__()
        self.mode = mode
        self.setFixedSize(36, 36)

    def set_mode(self, mode: str):
        self.mode = mode
        self.update()

    def paintEvent(self, _event):
        c = TOKENS[self.mode]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c["accent"]))
        p.drawRoundedRect(QRectF(0, 0, 36, 36), 11, 11)
        fg = QColor(c["accent_text"])
        pen = QPen(fg)
        pen.setWidthF(1.8)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        path = QPainterPath()
        pts = ((18, 6.5), (28, 12.3), (28, 23.7), (18, 29.5), (8, 23.7), (8, 12.3))
        path.moveTo(*pts[0])
        for x, y in pts[1:]:
            path.lineTo(x, y)
        path.closeSubpath()
        p.drawPath(path)
        for r in (4.5, 8.5):
            p.drawArc(QRectF(18 - r, 22 - r, 2 * r, 2 * r), 50 * 16, 80 * 16)
        p.setPen(Qt.NoPen)
        p.setBrush(fg)
        p.drawEllipse(QRectF(16.7, 20.7, 2.6, 2.6))
        p.end()


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings, runtime: Runtime, mode: str, sys_dark: bool | None = None):
        super().__init__()
        self.settings, self.runtime, self.mode = settings, runtime, mode
        app = QApplication.instance()
        if app is not None:
            app.setStyle("Fusion")
            apply_theme(app, mode)
        self.sys_dark = (mode == "dark") if sys_dark is None else sys_dark
        self._keep: list = []
        self._passphrase = ""
        self.setWindowTitle(f"RouterForge {__version__}" + ("  [demo]" if runtime.demo else ""))
        icon_path = Path(__file__).resolve().parents[1] / "data" / "routerforge.ico"
        if icon_path.is_file():
            icon = QIcon(str(icon_path))
            if app is not None:
                app.setWindowIcon(icon)
            self.setWindowIcon(icon)
        self.resize(1120, 740)
        self.setMinimumSize(980, 640)
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        shell = QVBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        header = QFrame()
        header.setObjectName("appHeader")
        header.setFixedHeight(65)
        brand = QHBoxLayout(header)
        brand.setContentsMargins(24, 0, 24, 0)
        brand.setSpacing(15)
        self.logo = LogoMark(mode)
        brand.addWidget(self.logo)
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(label("RouterForge", "brand", False))
        names.addWidget(label(f"v{__version__}", "brandVer", False))
        brand.addLayout(names)
        brand.addStretch(1)
        if runtime.demo:
            brand.addWidget(label("DEMO", "brandVer", False))
        shell.addWidget(header)

        body = QWidget()
        lay = QHBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(230)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(16, 16, 16, 16)
        sl.setSpacing(6)
        self.stack = QStackedWidget()
        self.dashboard = DashboardPage(self)
        self.setup = SetupPage(self)
        self.maintenance = MaintenancePage(self)
        self.snapshots = SnapshotsPage(self)
        self.prefs = SettingsPage(self)
        self.diagnostics = DiagnosticsPage(self)
        self.pages = [self.dashboard, self.setup, self.maintenance, self.snapshots, self.prefs, self.diagnostics]
        self.nav_keys = ["ui.home", "ui.setup", "ui.maint", "ui.snaps", "ui.settings", "ui.diagnostics"]
        group = QButtonGroup(self)
        group.setExclusive(True)
        self.nav = []
        for i, page in enumerate(self.pages):
            b = QPushButton()
            b.setObjectName("nav")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            group.addButton(b, i)
            self.nav.append(b)
            self.stack.addWidget(page)
        # Match the concept's visual order without changing the existing page IDs.
        for index in (0, 1, 2, 5, 3, 4):
            sl.addWidget(self.nav[index])
        group.button(0).setChecked(True)
        group.idClicked.connect(self.switch)
        sl.addStretch(1)
        lay.addWidget(side)
        lay.addWidget(self.stack, 1)
        shell.addWidget(body, 1)
        self._nav_text()

    def _nav_text(self):
        for b, key in zip(self.nav, self.nav_keys):
            b.setText(t(key))

    def retranslate(self):
        self.setWindowTitle(f"RouterForge {__version__}" + ("  [demo]" if self.runtime.demo else ""))
        self._nav_text()
        for page in self.pages:
            page.retranslate()

    def apply_appearance(self):
        """Apply language and theme from the settings to the running window (called after Save)."""
        set_language(self.settings.lang)
        self.mode = resolve(self.settings.theme, self.sys_dark)
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, self.mode)
        self.logo.set_mode(self.mode)
        self.retranslate()

    def switch(self, i: int):
        self.stack.setCurrentIndex(i)
        self.nav[i].setChecked(True)
        if i == 3:
            self.snapshots.reload()

    def keep(self, worker):
        """Hold a reference to a running QThread so it is not garbage-collected mid-run."""
        self._keep = [w for w in self._keep if w.isRunning()] + [worker]

    def passphrase(self) -> str:
        return self._passphrase if self.settings.encrypt_secrets else ""

    def set_passphrase(self, value: str):
        self._passphrase = value


def main(demo: bool = False) -> int:
    if sys.platform == "win32":
        # Match the installer shortcuts so pinned and running windows share an icon.
        import ctypes
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("theaceem.RouterForge")
        except (AttributeError, OSError):
            pass
    settings = Settings.load()
    set_language(settings.lang)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    sys_dark = app.palette().window().color().lightness() < 128   # read before our own style/palette are set
    app.setStyle("Fusion")
    mode = resolve(settings.theme, sys_dark)
    apply_theme(app, mode)
    win = MainWindow(settings, Runtime(demo or "--demo" in sys.argv), mode, sys_dark)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
