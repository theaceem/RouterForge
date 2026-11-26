"""RouterForge — тёмный интерфейс (tkinter, входит в стандартный Python для Windows)."""

import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import rf_core as C
from rf_transport import TransportError

BG, CARD, FIELD, BORDER = "#0d0f14", "#151922", "#1c212c", "#2a3140"
FG, MUTED, ACCENT, ACCENT_H = "#e8ebf1", "#7f8896", "#7c5cff", "#9378ff"
OK, WARN, BAD = "#3ddc97", "#ffb020", "#ff5d6c"
FONT = ("Segoe UI", 10)
FONT_B = ("Segoe UI", 10, "bold")
MONO = ("Consolas", 9)
SETTINGS = Path.home() / ".routerforge.json"
SPIN = "◐◓◑◒"


class FlatButton(tk.Label):
    def __init__(self, master, text, command, bg=ACCENT, hover=ACCENT_H, fg="#ffffff", font=FONT_B, padx=18, pady=9):
        super().__init__(master, text=text, bg=bg, fg=fg, font=font, padx=padx, pady=pady, cursor="hand2")
        self._bg, self._hover, self._cmd, self._enabled = bg, hover, command, True
        self.bind("<Enter>", lambda e: self._enabled and self.config(bg=self._hover))
        self.bind("<Leave>", lambda e: self._enabled and self.config(bg=self._bg))
        self.bind("<Button-1>", lambda e: self._enabled and self._cmd())

    def set_enabled(self, on):
        self._enabled = on
        self.config(bg=self._bg if on else "#2a2f3a", fg="#ffffff" if on else MUTED, cursor="hand2" if on else "arrow")

    def set_text(self, t):
        self.config(text=t)


class Field:
    def __init__(self, parent, label, hint="", show=None, row=0):
        tk.Label(parent, text=label, bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w").grid(row=row * 2, column=0, sticky="w", pady=(10, 3))
        self.var = tk.StringVar()
        self.entry = tk.Entry(parent, textvariable=self.var, bg=FIELD, fg=FG, insertbackground=FG, relief="flat", font=FONT,
                              highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT, show=show or "")
        self.entry.grid(row=row * 2 + 1, column=0, sticky="ew", ipady=7)
        self.hint = hint

    def get(self):
        return self.var.get().strip()

    def set_state(self, on):
        self.entry.config(state="normal" if on else "disabled")


def open_folder(path):
    try:
        if sys.platform == "win32":
            os.startfile(path)  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception:
        pass


class GuiHooks(C.Hooks):
    def renew_dhcp(self):
        if sys.platform == "win32":
            try:
                subprocess.run(["ipconfig", "/renew"], capture_output=True, timeout=40,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            except Exception:
                pass


class App:
    def __init__(self, root, demo=False):
        self.root, self.demo = root, demo
        self.q = queue.Queue()
        self.cancel = threading.Event()
        self.running = False
        self.t0 = 0.0
        self.stage_widgets = {}
        self.stage_state = {}
        self.spin_i = 0
        self.last_done = None
        self.settings = self._load_settings()
        self.world = None

        root.title("RouterForge" + ("  ·  ДЕМО (эмулятор)" if demo else ""))
        root.configure(bg=BG)
        root.geometry("1120x780")
        root.minsize(980, 700)
        self._style()
        self._build()
        self.root.after(100, self._pump)

    # — настройки (только несекретное) —
    def _load_settings(self):
        try:
            return json.loads(SETTINGS.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save_settings(self):
        try:
            SETTINGS.write_text(json.dumps({"model": self.model_var.get(), "host": self.host.get(),
                                            "set_root": bool(self.root_pw_var.get())}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def _style(self):
        st = ttk.Style()
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure("TCombobox", fieldbackground=FIELD, background=FIELD, foreground=FG, bordercolor=BORDER,
                     arrowcolor=FG, lightcolor=FIELD, darkcolor=FIELD, padding=6)
        st.map("TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", FG)],
               selectbackground=[("readonly", FIELD)], selectforeground=[("readonly", FG)])
        self.root.option_add("*TCombobox*Listbox.background", FIELD)
        self.root.option_add("*TCombobox*Listbox.foreground", FG)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.root.option_add("*TCombobox*Listbox.font", FONT)

    # — интерфейс —
    def _build(self):
        r = self.root
        head = tk.Frame(r, bg=BG)
        head.pack(fill="x", padx=28, pady=(22, 8))
        tk.Label(head, text="Router", bg=BG, fg=FG, font=("Segoe UI", 22, "bold")).pack(side="left")
        tk.Label(head, text="Forge", bg=BG, fg=ACCENT, font=("Segoe UI", 22, "bold")).pack(side="left")
        tk.Label(head, text="   настройка VPN-роутера под ключ", bg=BG, fg=MUTED, font=FONT).pack(side="left", pady=(8, 0))
        self.clock = tk.Label(head, text="", bg=BG, fg=MUTED, font=("Consolas", 11))
        self.clock.pack(side="right")

        body = tk.Frame(r, bg=BG)
        body.pack(fill="both", expand=True, padx=28, pady=(6, 20))
        body.columnconfigure(0, weight=0, minsize=400)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        # левая карточка
        left = tk.Frame(body, bg=CARD, padx=22, pady=14, highlightthickness=1, highlightbackground=BORDER)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 18))
        left.columnconfigure(0, weight=1)
        self.f_sub = Field(left, "ПОДПИСКА  ·  ссылка vless:// или URL подписки", row=0)
        tk.Label(left, text="МОДЕЛЬ РОУТЕРА", bg=CARD, fg=MUTED, font=("Segoe UI", 9)).grid(row=2, column=0, sticky="w", pady=(10, 3))
        mrow = tk.Frame(left, bg=CARD)
        mrow.grid(row=3, column=0, sticky="ew")
        mrow.columnconfigure(0, weight=1)
        self.model_var = tk.StringVar(value=self.settings.get("model") or C.AUTO_TITLE)
        self.model_box = ttk.Combobox(mrow, textvariable=self.model_var, values=C.profile_titles(), state="readonly", font=FONT)
        self.model_box.grid(row=0, column=0, sticky="ew")
        self.btn_detect = FlatButton(mrow, "Определить", self._detect, bg="#252b38", hover="#2f3646", font=("Segoe UI", 9, "bold"), padx=12, pady=6)
        self.btn_detect.grid(row=0, column=1, padx=(8, 0))
        self.detect_lbl = tk.Label(left, text="", bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left", wraplength=350)
        self.detect_lbl.grid(row=4, column=0, sticky="w", pady=(4, 0))
        self.f_pw = Field(left, "ПАРОЛЬ РОУТЕРА  ·  у свежего OpenWrt пустой", show="•", row=3)
        self.f_ssid = Field(left, "НАЗВАНИЕ БУДУЩЕЙ СЕТИ", row=4)
        self.f_key = Field(left, "ПАРОЛЬ БУДУЩЕЙ СЕТИ  ·  8–63 символа, латиница", row=5)

        self.btn_start = FlatButton(left, "ЗАПУСТИТЬ", self._start, font=("Segoe UI", 12, "bold"), pady=13)
        self.btn_start.grid(row=12, column=0, sticky="ew", pady=(20, 0))

        self.adv_open = False
        self.adv_btn = tk.Label(left, text="▸ Дополнительно", bg=CARD, fg=MUTED, font=("Segoe UI", 9), cursor="hand2")
        self.adv_btn.grid(row=13, column=0, sticky="w", pady=(14, 0))
        self.adv_btn.bind("<Button-1>", lambda e: self._toggle_adv())
        self.adv = tk.Frame(left, bg=CARD)
        self.adv.grid(row=14, column=0, sticky="ew")
        self.adv.columnconfigure(0, weight=1)
        self.host = Field(self.adv, "IP РОУТЕРА  ·  пусто = авто (192.168.1.1 → 192.168.50.1)", row=0)
        self.host.var.set(self.settings.get("host", ""))
        self.f_fw = Field(self.adv, "СВОЙ ФАЙЛ ПРОШИВКИ (*.bin sysupgrade)  ·  пусто = скачать официальный OpenWrt", row=1)
        self.root_pw_var = tk.IntVar(value=1 if self.settings.get("set_root", True) else 0)
        tk.Checkbutton(self.adv, text="Задать случайный root-пароль (сохраню в отчёте)", variable=self.root_pw_var, bg=CARD, fg=FG,
                       selectcolor=FIELD, activebackground=CARD, activeforeground=FG, font=("Segoe UI", 9),
                       highlightthickness=0, bd=0).grid(row=4, column=0, sticky="w", pady=(10, 0))
        self.btn_xmir = FlatButton(self.adv, "Скачать образы для XMiR", self._xmir_images, bg="#252b38", hover="#2f3646",
                                   font=("Segoe UI", 9, "bold"), padx=12, pady=6)
        self.btn_xmir.grid(row=5, column=0, sticky="w", pady=(10, 0))
        self.adv.grid_remove()

        # правая часть
        right = tk.Frame(body, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")
        right.rowconfigure(2, weight=1)
        right.columnconfigure(0, weight=1)
        top = tk.Frame(right, bg=BG)
        top.grid(row=0, column=0, sticky="ew")
        self.timer = tk.Label(top, text="0:00", bg=BG, fg=FG, font=("Segoe UI", 40, "bold"))
        self.timer.pack(side="left")
        self.timer_sub = tk.Label(top, text="  готов к запуску", bg=BG, fg=MUTED, font=FONT)
        self.timer_sub.pack(side="left", pady=(18, 0))

        stages = tk.Frame(right, bg=CARD, padx=16, pady=10, highlightthickness=1, highlightbackground=BORDER)
        stages.grid(row=1, column=0, sticky="ew", pady=(6, 12))
        stages.columnconfigure(2, weight=1)
        for i, (sid, title) in enumerate(C.STAGES):
            ic = tk.Label(stages, text="○", bg=CARD, fg=MUTED, font=("Segoe UI", 11), width=2)
            ic.grid(row=i, column=0, sticky="w", pady=2)
            tl = tk.Label(stages, text=title, bg=CARD, fg=MUTED, font=FONT, anchor="w", width=26)
            tl.grid(row=i, column=1, sticky="w")
            nt = tk.Label(stages, text="", bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left", wraplength=420)
            nt.grid(row=i, column=2, sticky="w", padx=(8, 0))
            self.stage_widgets[sid] = (ic, tl, nt)
            self.stage_state[sid] = "pending"

        logf = tk.Frame(right, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        logf.grid(row=2, column=0, sticky="nsew")
        self.log_text = tk.Text(logf, bg=CARD, fg="#aab2c0", font=MONO, relief="flat", height=8, wrap="word",
                                padx=10, pady=8, state="disabled", insertbackground=FG, highlightthickness=0)
        self.log_text.pack(fill="both", expand=True)

        self.banner = tk.Frame(right, bg=CARD, padx=16, pady=12, highlightthickness=1, highlightbackground=BORDER)
        self.banner_lbl = tk.Label(self.banner, text="", bg=CARD, fg=FG, font=FONT, justify="left", anchor="w", wraplength=620)
        self.banner_lbl.pack(side="left", fill="x", expand=True)
        self.banner_btns = tk.Frame(self.banner, bg=CARD)
        self.banner_btns.pack(side="right")
        self.btn_copy = FlatButton(self.banner_btns, "Копировать данные", self._copy_result, bg="#252b38", hover="#2f3646", font=("Segoe UI", 9, "bold"), padx=12, pady=6)
        self.btn_open = FlatButton(self.banner_btns, "Открыть папку", self._open_result, bg="#252b38", hover="#2f3646", font=("Segoe UI", 9, "bold"), padx=12, pady=6)
        self.btn_copy.pack(side="left", padx=(0, 6))
        self.btn_open.pack(side="left")
        self.banner.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        self.banner.grid_remove()

        self._tick()

    def _toggle_adv(self):
        self.adv_open = not self.adv_open
        if self.adv_open:
            self.adv.grid()
            self.adv_btn.config(text="▾ Дополнительно")
        else:
            self.adv.grid_remove()
            self.adv_btn.config(text="▸ Дополнительно")

    # — логирование и состояние —
    def _log(self, text):
        self.log_text.config(state="normal")
        self.log_text.insert("end", f"{C.now().strftime('%H:%M:%S')}  {text}\n")
        self.log_text.see("end")
        self.log_text.config(state="disabled")

    def _set_stage(self, sid, status, note=""):
        ic, tl, nt = self.stage_widgets[sid]
        self.stage_state[sid] = status
        sym, col = {"pending": ("○", MUTED), "run": (SPIN[self.spin_i % 4], ACCENT), "ok": ("✓", OK),
                    "warn": ("!", WARN), "fail": ("✗", BAD)}[status]
        ic.config(text=sym, fg=col)
        tl.config(fg=FG if status in ("run", "ok", "warn", "fail") else MUTED)
        nt.config(text=note, fg=BAD if status == "fail" else WARN if status == "warn" else MUTED)

    def _reset_stages(self):
        for sid, _ in C.STAGES:
            self._set_stage(sid, "pending", "")

    def _tick(self):
        self.clock.config(text=C.now().strftime("МСК  %d.%m.%Y  %H:%M:%S"))
        if self.running:
            self.timer.config(text=C.fmt_dur(time.monotonic() - self.t0))
            self.spin_i += 1
            for sid, st in self.stage_state.items():
                if st == "run":
                    self.stage_widgets[sid][0].config(text=SPIN[self.spin_i % 4])
        self.root.after(250, self._tick)

    # — запуск —
    def _set_inputs(self, on):
        for f in (self.f_sub, self.f_pw, self.f_ssid, self.f_key, self.host, self.f_fw):
            f.set_state(on)
        self.model_box.config(state="readonly" if on else "disabled")
        self.btn_detect.set_enabled(on)

    def _make_factory(self):
        if self.demo:
            from rf_fake import FakeWorld
            self.world = FakeWorld(pc_needs_renew=True, state="initramfs")
            return self.world.factory
        from rf_transport import make_paramiko_transport
        return make_paramiko_transport

    def _start(self):
        if self.running:
            if self.cancel.is_set():
                return
            self.cancel.set()
            self.btn_start.set_text("Останавливаю…")
            return
        sub, ssid, key = self.f_sub.get(), self.f_ssid.get(), self.f_key.var.get()
        problems = []
        if not sub:
            problems.append("Вставьте подписку (vless:// или URL).")
        problems += C.validate_wifi(ssid, key)
        if problems:
            self._show_banner("fail", "\n".join(problems))
            return
        self._save_settings()
        self.banner.grid_remove()
        self._reset_stages()
        self.log_text.config(state="normal"); self.log_text.delete("1.0", "end"); self.log_text.config(state="disabled")
        params = C.JobParams(subscription=sub, model_title=self.model_var.get(), password=self.f_pw.var.get(), ssid=ssid,
                             wifi_key=key, host=self.host.get(), set_root_password=bool(self.root_pw_var.get()),
                             firmware_path=self.f_fw.get())
        self.cancel = threading.Event()
        self.running = True
        self.t0 = time.monotonic()
        self.timer_sub.config(text="  идёт настройка…")
        self.btn_start.set_text("ОСТАНОВИТЬ")
        self._set_inputs(False)
        threading.Thread(target=self._worker, args=(params,), daemon=True).start()

    def _worker(self, params):
        try:
            factory = self._make_factory()
            hooks = GuiHooks()
            if self.demo:
                hooks.renew_dhcp = self.world.hooks_renew
                hooks.pc_exit_ip = lambda: "48.103.231.160"

            def emit(ev):
                if self.demo and ev.get("type") == "stage" and ev["status"] == "run":
                    time.sleep(0.35)
                self.q.put(ev)

            job = C.Job(params, factory, hooks=hooks, emit=emit, cancel=self.cancel)
            if self.demo:
                import os
                import tempfile
                fake_fw = Path(tempfile.mkdtemp()) / "demo.bin"
                fake_fw.write_bytes(os.urandom(5 * 1024 * 1024))
                job.firmware_fetch = lambda d, n, log: fake_fw
                job.FLASH_PAUSE = 1
            job.run()
        except Exception as exc:
            self.q.put({"type": "done", "status": "failed", "message": f"Внутренняя ошибка: {exc!r}", "dir": ""})

    def _pump(self):
        try:
            while True:
                ev = self.q.get_nowait()
                t = ev.get("type")
                if t == "log":
                    self._log(ev["text"])
                elif t == "stage":
                    self._set_stage(ev["id"], ev["status"], ev.get("note", "") if ev["status"] != "run" else "")
                elif t == "done":
                    self._finish(ev)
                elif t == "detect":
                    self._detect_result(ev)
                elif t == "xmir":
                    self._xmir_result(ev)
        except queue.Empty:
            pass
        self.root.after(100, self._pump)

    def _finish(self, ev):
        self.running = False
        self.last_done = ev
        self.timer.config(text=C.fmt_dur(ev.get("seconds", time.monotonic() - self.t0)))
        self.timer_sub.config(text="  " + {"ok": "готово", "warn": "готово с замечаниями", "failed": "остановлено"}[ev["status"]])
        self.btn_start.set_text("ЗАПУСТИТЬ")
        self._set_inputs(True)
        if ev["status"] == "failed":
            self._show_banner("fail", ev.get("message") or "Ошибка.", ev.get("dir"))
        else:
            lines = [f"Wi-Fi:  {ev['ssid']}   /   {ev['wifi_key']}"]
            if ev.get("root_pw"):
                lines.append(f"Root-пароль роутера:  {ev['root_pw']}")
            lines.append(f"Папка клиента: {ev['dir']}")
            if ev.get("warnings"):
                lines += ["", "Замечания:"] + ["• " + w for w in ev["warnings"]]
            self._show_banner("ok" if ev["status"] == "ok" else "warn", "\n".join(lines), ev.get("dir"))

    def _show_banner(self, kind, text, folder=None):
        col = {"ok": OK, "warn": WARN, "fail": BAD}[kind]
        head = {"ok": "ГОТОВО", "warn": "ГОТОВО, ЕСТЬ ЗАМЕЧАНИЯ", "fail": "НЕ ВЫШЛО"}[kind]
        self.banner.config(highlightbackground=col)
        self.banner_lbl.config(text=f"{head}\n{text}", fg=FG)
        self.btn_copy.pack_forget()
        self.btn_open.pack_forget()
        if kind != "fail":
            self.btn_copy.pack(side="left", padx=(0, 6))
        if folder:
            self.btn_open.pack(side="left")
        self.banner.grid()

    def _copy_result(self):
        ev = self.last_done or {}
        txt = f"Wi-Fi: {ev.get('ssid', '')} / {ev.get('wifi_key', '')}"
        if ev.get("root_pw"):
            txt += f"\nRoot-пароль: {ev['root_pw']}"
        self.root.clipboard_clear()
        self.root.clipboard_append(txt)

    def _open_result(self):
        if self.last_done and self.last_done.get("dir"):
            open_folder(self.last_done["dir"])

    # — «Определить» —
    def _detect(self):
        if self.running:
            return
        self.detect_lbl.config(text="Подключаюсь…", fg=MUTED)
        self.btn_detect.set_enabled(False)

        def work():
            try:
                factory = self._make_factory()
                prof, info, host = C.quick_detect(factory, self.f_pw.var.get(), self.host.get())
                self.q.put({"type": "detect", "ok": True, "profile": prof, "info": info, "host": host})
            except (C.StageError, TransportError) as exc:
                self.q.put({"type": "detect", "ok": False, "msg": getattr(exc, "msg", str(exc))})
            except Exception as exc:
                self.q.put({"type": "detect", "ok": False, "msg": repr(exc)})

        threading.Thread(target=work, daemon=True).start()

    def _xmir_images(self):
        self.detect_lbl.config(text="Скачиваю образы OpenWrt для XMiR…", fg=MUTED)
        self.btn_xmir.set_enabled(False)

        def work():
            try:
                d = Path.home() / "RouterForge" / "firmware"
                lines = []
                for name in (C.FW_INITRAMFS, C.FW_SYSUPGRADE):
                    C.fetch_firmware(d, name, log=lambda s: None)
                self.q.put({"type": "xmir", "ok": True, "dir": str(d)})
            except C.StageError as exc:
                self.q.put({"type": "xmir", "ok": False, "msg": exc.msg})
            except Exception as exc:
                self.q.put({"type": "xmir", "ok": False, "msg": repr(exc)})

        threading.Thread(target=work, daemon=True).start()

    def _xmir_result(self, ev):
        self.btn_xmir.set_enabled(True)
        if ev["ok"]:
            self.detect_lbl.config(text=f"✓ Образы скачаны и сверены: {ev['dir']}", fg=OK)
            open_folder(ev["dir"])
        else:
            self.detect_lbl.config(text="✗ " + ev["msg"], fg=BAD)

    def _detect_result(self, ev):
        self.btn_detect.set_enabled(True)
        if not ev["ok"]:
            self.detect_lbl.config(text="✗ " + ev["msg"], fg=BAD)
            return
        info, prof = ev["info"], ev["profile"]
        board = info.get("BOARD", "?")
        st = info.get("STATE")
        if st == "stock":
            self.detect_lbl.config(text="! Заводская прошивка Xiaomi: сначала XMiR (пункты 2 → 7), "
                                        "образы — кнопка в «Дополнительно».", fg=WARN)
            return
        if st == "initramfs" and prof and prof.supported:
            self.model_var.set(prof.title)
            self.detect_lbl.config(text=f"✓ {prof.title} · OpenWrt во временной памяти — программа сама установит прошивку · {ev['host']}", fg=OK)
            return
        if prof and prof.supported:
            self.model_var.set(prof.title)
            self.detect_lbl.config(text=f"✓ {prof.title} · {board} · OpenWrt {info.get('RELEASE', '?')} · {ev['host']}", fg=OK)
        elif prof:
            self.detect_lbl.config(text=f"✗ {board}: {prof.refuse_reason}", fg=BAD)
        else:
            self.detect_lbl.config(text=f"✗ Модель не из списка: {board}", fg=BAD)


def main(demo=False):
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    App(root, demo=demo)
    root.mainloop()
