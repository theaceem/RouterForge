"""The setup scenario: from a fresh router to a working VPN, step by step, with rollback."""
from __future__ import annotations

import re
import secrets as _secrets
from pathlib import Path
import socket
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import exclusions, links
from .backends import Backend, VpnSpec, detect_installed, get_backend
from .backends.base import make_hwid
from .devices import PRELUDE, check_capabilities, match_profile, read_info
from .errors import AuthError, Cancelled, StageError, TransportError
from .firmware import Catalog
from .flasher import FlashTimings, flash_sysupgrade
from .i18n import t
from .settings import Settings
from .snapshots import Snapshot, restore_package_config, router_id_from, take_snapshot
from .wifi import wifi_script
from .util import fmt_dur, now, parse_kv, sh_quote, sha256_text, slugify, stamp_for_name

STAGES = ["connect", "detect", "firmware", "snap_before", "lan", "time", "net",
          "install", "vpn", "wifi", "system", "apply", "verify", "snap_after", "report"]


@dataclass
class JobParams:
    source: str = ""               # link or subscription URL, as pasted
    server_mode: str = "auto"      # auto (backend picks) | manual (picked_link)
    picked_link: str = ""
    ssid: str = ""
    wifi_password: str = ""
    root_password: str = ""        # current root password ("" on a fresh OpenWrt)
    host: str = ""                 # "" = auto-detect
    model: str = "auto"            # auto | profile key
    client: str = ""
    custom_exclusions: str = ""
    firmware_path: str = ""        # own image instead of the catalog one
    secrets_passphrase: str = ""   # encrypts the secrets file when settings.encrypt_secrets is on


@dataclass
class Hooks:
    pc_exit_ip: callable = lambda: ""
    renew_dhcp: callable = lambda: None
    cancelled: callable = lambda: False
    on_stage: callable = lambda name, state, detail="": None
    on_log: callable = print


@dataclass
class Waits:
    lan: float = 90
    reconnect: float = 40
    install: int = 900
    apply: int = 40
    flash: FlashTimings = field(default_factory=FlashTimings)
    exit_retries: int = 3
    exit_pause: float = 4


def gen_password(n: int = 16) -> str:
    alphabet = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(_secrets.choice(alphabet) for _ in range(n))


def validate_wifi(ssid: str, password: str):
    if not (1 <= len(ssid.encode("utf-8")) <= 32):
        raise ValueError("SSID must be 1-32 bytes")
    if not (8 <= len(password) <= 63) or not password.isascii() or not password.isprintable():
        raise ValueError("Wi-Fi password: 8-63 printable ASCII characters")


class Job:
    CANDIDATES = ("192.168.1.1", "192.168.0.1")

    def __init__(self, settings: Settings, params: JobParams, factory, hooks: Hooks | None = None,
                 catalog: Catalog | None = None, waits: Waits | None = None):
        self.s, self.p, self.factory = settings, params, factory
        self.h = hooks or Hooks()
        self.catalog = catalog or Catalog()
        self.w = waits or Waits()
        self.tr = None
        self.host = params.host
        self.info: dict = {}
        self.profile = None
        self.backend: Backend | None = None
        self.snap_before: Snapshot | None = None
        self.snap_after: Snapshot | None = None
        self.expected: dict = {}
        self.spec: VpnSpec | None = None
        self.source = None
        self.exclusions: list = []
        self.warnings: list = []
        self.checks: list = []
        self.stage_log: list = []
        self.secrets: dict = {}
        self.baseline_ip = ""
        self.firmware_installed = ""
        self.started = now()

    # ---- plumbing -------------------------------------------------
    def log(self, msg):
        self.h.on_log(msg)

    def check_cancel(self):
        if self.h.cancelled():
            raise Cancelled()

    def run(self, script, timeout=60, on_line=None):
        return self.tr.run(script, timeout=timeout, on_line=on_line)

    def reconnect(self, host=None, passwords=None, wait=None):
        """(Re)open the SSH connection, waiting if the router is still restarting."""
        host = host or self.host
        pws = passwords if passwords is not None else self._passwords()
        deadline = time.monotonic() + (wait if wait is not None else self.w.reconnect)
        last = None
        while True:
            self.check_cancel()
            try:
                if self.tr:
                    try:
                        self.tr.close()
                    except Exception:
                        pass
                self.tr = self.factory(host, pws)
                self.host = host
                return
            except AuthError:
                raise
            except TransportError as exc:
                last = exc
                if time.monotonic() > deadline:
                    raise
                time.sleep(2)

    def _passwords(self):
        out = []
        for p in (self.secrets.get("root_password"), self.p.root_password, ""):
            if p is not None and p not in out:
                out.append(p)
        return out

    # ---- main loop ------------------------------------------------
    def execute(self) -> dict:
        t0 = time.monotonic()
        status, error = "ok", None
        steps = [(n, getattr(self, "st_" + n)) for n in STAGES]
        try:
            self._prepare_inputs()
            for name, fn in steps:
                self.check_cancel()
                ts = time.monotonic()
                self.h.on_stage(name, "run")
                self.log(f"▶ {t('st.' + name)}")
                try:
                    detail = fn() or ""
                except (Cancelled, StageError):
                    self.h.on_stage(name, "fail")
                    raise
                except TransportError as exc:
                    self.h.on_stage(name, "fail")
                    raise StageError(t("err.no_ssh"), f"{exc}") from exc
                dur = time.monotonic() - ts
                self.stage_log.append({"stage": name, "title": t("st." + name), "seconds": round(dur, 1), "detail": detail})
                self.h.on_stage(name, "done", detail)
                self.log(f"   ✓ {detail or t('done')} [{fmt_dur(dur)}]")
        except Cancelled:
            status, error = "cancelled", {"msg": t("cancelled"), "hint": ""}
            self.log("■ " + t("cancelled"))
        except StageError as exc:
            status, error = "fail", {"msg": exc.msg, "hint": exc.hint}
            self.log(f"✗ {exc.msg}" + (f"\n  → {exc.hint}" if exc.hint else ""))
            self._auto_rollback()
        except (ValueError, OSError) as exc:
            status, error = "fail", {"msg": str(exc), "hint": ""}
            self.log(f"✗ {exc}")
        else:
            if self.warnings:
                status = "warn"
        finally:
            try:
                if self.tr:
                    self.tr.close()
            except Exception:
                pass
        return {"status": status, "error": error, "seconds": round(time.monotonic() - t0, 1)}

    def _prepare_inputs(self):
        validate_wifi(self.p.ssid, self.p.wifi_password)
        if self.s.encrypt_secrets and not self.p.secrets_passphrase:
            raise ValueError("a passphrase is required to encrypt the secrets file")
        self.source = links.resolve_source(self.p.source)
        if self.p.server_mode == "manual":
            if not self.p.picked_link:
                raise ValueError("pick a server first")
            self.spec_kind, self.spec_link = "link", self.p.picked_link
        elif self.source.kind == "link":
            self.spec_kind, self.spec_link = "link", self.source.value
        else:
            self.spec_kind, self.spec_link = "subscription", ""
        host = ""
        if self.spec_link:
            host = links.parse_link(self.spec_link).host
        elif self.source.servers:
            host = self.source.host
        self.exclusions = exclusions.build_list(self.s, self.p.custom_exclusions, host)
        self.server_host = host
        if self.s.random_root_password:
            self.secrets["new_root_password"] = gen_password()

    # ---- stages ---------------------------------------------------
    def st_connect(self):
        hosts = [self.host] if self.host else []
        hosts += [h for h in (*self.CANDIDATES, self.s.lan_ip) if h not in hosts]
        last = None
        for h in hosts:
            self.check_cancel()
            try:
                self.reconnect(h, wait=0)
                try:
                    self.baseline_ip = self.h.pc_exit_ip() or ""
                except Exception:
                    self.baseline_ip = ""
                return h
            except AuthError:
                raise StageError(t("err.auth", host=h), t("hint.auth"))
            except TransportError as exc:
                last = exc
        raise StageError(t("err.no_ssh"), t("hint.no_ssh") + (f" ({last})" if last else ""))

    def st_detect(self):
        self.info = read_info(self.tr)
        state = self.info["STATE"]
        board = self.info.get("BOARD", "")
        if state == "stock":
            prof = match_profile(board)
            instr = (prof.stock.get("instructions") or {})
            raise StageError(t("err.stock"), instr.get(self.s.lang) or instr.get("en", ""))
        if not board:
            raise StageError(t("err.no_board"))
        self.profile = match_profile(board)
        if not self.profile.supported:
            raise StageError(t("err.refused_profile", board=board), self.profile.refuse_reason)
        if self.p.model not in ("auto", "", self.profile.key):
            raise StageError(t("err.model_mismatch", chosen=self.p.model, found=self.profile.title), t("hint.model_mismatch"))
        # a VPN that already runs makes the "exit IP changed" proof meaningless (baseline is the VPN IP)
        self.baseline_reliable = self.info.get("SINGBOX") != "1"
        self.warnings += check_capabilities(self.info, need_backend_space=(state == "openwrt"))
        if self.profile.status == "generic":
            self.warnings.append(t("warn.generic_profile", board=board))
        return f"{self.info.get('MODEL') or board} · OpenWrt {self.info.get('RELEASE')} · {self.profile.status}"

    def st_firmware(self):
        if self.info["STATE"] != "initramfs":
            return t("fw.already")
        board = self.info["BOARD"]
        if self.p.firmware_path:
            data = Path(self.p.firmware_path).read_bytes()
            name = self.p.firmware_path
        else:
            version = self.catalog.default_version(self.s.openwrt_version)
            ref = self.catalog.find_image(version, board, "sysupgrade", self.info.get("TARGET", ""), pins=self.profile.pins)
            path = self.catalog.fetch(ref, self.s.root / "firmware" / version, self.log)
            data, name = path.read_bytes(), ref.name
        req = tuple(f"{n.lower()}.bin" for n in self.profile.factory_partitions) if self.profile.require_factory_backup_on_flash else ()
        snap = take_snapshot(self.tr, self.s.root, router_id_from(self.info), "before-flash", self.log, require=req, info=self.info)
        self.log(f"   snapshot: {snap.name}")
        self.tr, self.info = flash_sysupgrade(self.tr, self.factory, self.host, data, self.log, self.check_cancel, self.w.flash)
        self.secrets["root_password"] = ""
        self.firmware_installed = self.info.get("RELEASE", "")
        return t("fw.flashed", rel=self.firmware_installed)

    def st_snap_before(self):
        self.info = read_info(self.tr)
        self.warnings += [w for w in check_capabilities(self.info) if w not in self.warnings]
        req = tuple(f"{n.lower()}.bin" for n in (self.profile.factory_partitions if self.profile else ()))
        self.snap_before = take_snapshot(self.tr, self.s.root, router_id_from(self.info), "before", self.log, require=req, info=self.info)
        self.rid = router_id_from(self.info)
        return self.snap_before.name

    def st_lan(self):
        ip = self.s.lan_ip
        out = self.run(PRELUDE + 'uci -q get network.lan.ipaddr | head -n1\n')[1].strip()
        if out == ip:
            return t("lan.already", ip=ip)
        self.run(PRELUDE + f'''
uci set network.lan.ipaddr={sh_quote(ip)}
uci set network.lan.netmask={sh_quote(self.s.lan_mask)}
uci commit network
echo LAN_COMMITTED
nohup sh -c 'sleep 2; $R/etc/init.d/network restart; $R/etc/init.d/dnsmasq restart' >/dev/null 2>&1 &
exit 0
''', timeout=30)
        try:
            self.tr.close()
        except Exception:
            pass
        deadline = time.monotonic() + self.w.lan
        while time.monotonic() < deadline:
            self.check_cancel()
            self.h.renew_dhcp()
            try:
                self.reconnect(ip, wait=0)
                return t("lan.moved", ip=ip)
            except AuthError:
                raise
            except TransportError:
                time.sleep(2)
        raise StageError(t("lan.lost", ip=ip), t("hint.lan_lost"))

    def st_time(self):
        dt = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        code, out = self.run(PRELUDE + f'''
date -u -s "{dt}" >/dev/null 2>&1
uci set system.@system[0].zonename={sh_quote(self.s.timezone)}
uci set system.@system[0].timezone={sh_quote(self.s.tz_posix)}
uci set system.ntp.enabled='1' 2>/dev/null
uci commit system
$R/etc/init.d/system reload >/dev/null 2>&1
$R/etc/init.d/sysntpd restart >/dev/null 2>&1
echo "NOW=$(date +%s)"
''', timeout=40)
        drift = abs(int(parse_kv(out).get("NOW", "0") or 0) - int(time.time()))
        if drift > 120:
            raise StageError(t("time.drift", drift=drift))
        return t("time.ok", tz=self.s.timezone, drift=drift)

    def st_net(self):
        code, out = self.run(PRELUDE + r'''
n=0; ok=0
while [ $n -lt 10 ]; do nslookup github.com >/dev/null 2>&1 && { ok=1; break; }; n=$((n+1)); sleep 2; done
echo "DNS=$ok"
echo "WAN=$(ifstatus wan 2>/dev/null | jsonfilter -e '@["ipv4-address"][0].address' 2>/dev/null)"
''', timeout=60)
        kv = parse_kv(out)
        if kv.get("DNS") != "1":
            raise StageError(t("net.none"), t("hint.net"))
        return t("net.ok", wan=kv.get("WAN") or "?")

    def st_install(self):
        installed = detect_installed(read_info(self.tr), self.s)
        want = self.s.backend
        self.backend = get_backend(want, self.s)
        probe = parse_kv(self.run(self.backend.version_script())[1])
        if probe.get("INSTALLED") == "1":
            return t("inst.already", ver=probe.get("PKG_VER") or self.backend.name)
        code, out = self.run(self.backend.install_script(self.s.install_ref), timeout=self.w.install,
                             on_line=lambda ln: self.log("   · " + ln[:140]))
        kv = parse_kv(out)
        if "FETCH_FAIL" in out:
            raise StageError(t("inst.fetch_fail"), t("hint.net"))
        if kv.get("INSTALLED") != "1":
            raise StageError(t("inst.failed", name=self.backend.name), out.strip()[-300:])
        return kv.get("PKG_VER") or self.backend.name

    def st_vpn(self):
        self.spec = VpnSpec(kind=self.spec_kind, link=self.spec_link, subscription=self.source.value if self.spec_kind == "subscription" else "",
                            lan_net=self.s.lan_net, domains=self.exclusions, server_host=self.server_host,
                            model=self.info.get("MODEL", ""), release=self.info.get("RELEASE", ""),
                            hwid=make_hwid(self.info.get("MAC", ""), self.info.get("BOARD", "")), fresh=True)
        script, self.expected = self.backend.configure(self.spec)
        if not getattr(self.backend, "verified", True):
            self.warnings.append(t("vpn.draft"))
        code, out = self.run(script, timeout=60)
        if "VPN_COMMITTED" not in out:
            raise StageError(t("vpn.write_fail"), out.strip()[-300:])
        return t("vpn.done", n=len(self.exclusions), net=self.s.lan_net)

    def st_wifi(self):
        cc, ssid, pw = self.s.country, self.p.ssid, self.p.wifi_password
        code, out = self.run(wifi_script(cc, ssid, pw), timeout=40)
        if "NO_RADIO" in out:
            raise StageError(t("wifi.no_radio"))
        n = parse_kv(out).get("WIFI_COMMITTED")
        if not n:
            raise StageError(t("wifi.write_fail"), out.strip()[-300:])
        self.radios = int(n)
        return t("wifi.done", ssid=ssid, n=n, cc=cc)

    def st_system(self):
        new = self.secrets.get("new_root_password")
        if not new:
            return t("sys.skipped")
        code, out = self.run(PRELUDE + f"printf '%s\\n%s\\n' {sh_quote(new)} {sh_quote(new)} | passwd root >/dev/null 2>&1 && echo PASSWD_OK\n", timeout=30)
        if "PASSWD_OK" not in out:
            raise StageError(t("sys.fail"))
        probe = self.factory(self.host, [new])          # re-login proves the password really works
        probe.close()
        self.secrets["root_password"] = new
        return t("sys.ok")

    def st_apply(self):
        code, out = self.run(self.backend.apply_script(self.w.apply), timeout=self.w.apply + 60)
        self.run(PRELUDE + "wifi reload >/dev/null 2>&1; echo ok\n", timeout=60)
        if parse_kv(out).get("SERVICE") != "1":
            raise StageError(t("apply.fail"), t("hint.apply"))
        return t("apply.ok")

    def _verify_script(self):
        want = {"ssid": sha256_text(self.p.ssid), "key": sha256_text(self.p.wifi_password)}
        return self.backend.verify_script(self.expected) + PRELUDE + f'''
echo "SSID_SHA=$(printf '%s' "$(uci -q get 'wireless.@wifi-iface[0].ssid')" | sha256sum | cut -d' ' -f1)"
echo "KEY_SHA=$(printf '%s' "$(uci -q get 'wireless.@wifi-iface[0].key')" | sha256sum | cut -d' ' -f1)"
echo "COUNTRY=$(uci -q get wireless.radio0.country)"
echo "TZ=$(uci -q get system.@system[0].zonename)"
echo "LANIP=$(uci -q get network.lan.ipaddr)"
echo "RADIOS_UP=$(wifi status 2>/dev/null | grep -c '"up": true')"
''', want

    def st_verify(self):
        script, want = self._verify_script()
        code, out = self.run(script, timeout=60)
        kv = parse_kv(out)
        checks = self.backend.verify(kv, self.expected, self.spec)
        from .backends.base import Check
        checks += [
            Check("chk.ssid", kv.get("SSID_SHA") == want["ssid"]),
            Check("chk.wifikey", kv.get("KEY_SHA") == want["key"]),
            Check("chk.country", kv.get("COUNTRY") == self.s.country, True, {"cc": self.s.country}),
            Check("chk.tz", kv.get("TZ") == self.s.timezone, True, {"tz": self.s.timezone}),
            Check("chk.lan", kv.get("LANIP") == self.s.lan_ip, True, {"ip": self.s.lan_ip}),
            Check("chk.radios", int(kv.get("RADIOS_UP") or 0) >= getattr(self, "radios", 1), False),
        ]
        checks.append(self._exit_check())
        self.checks = [{"name": t(c.key, **c.args), "ok": c.ok, "hard": c.hard} for c in checks]
        for c in self.checks:
            self.log(f"   {'✓' if c['ok'] else ('✗' if c['hard'] else '·')} {c['name']}")
        hard_bad = [c["name"] for c in self.checks if not c["ok"] and c["hard"]]
        if hard_bad:
            raise StageError(t("verify.bad", items="; ".join(hard_bad)), t("hint.verify"))
        soft_bad = [c["name"] for c in self.checks if not c["ok"]]
        if soft_bad:
            self.warnings.append(t("verify.soft", items="; ".join(soft_bad)))
        return t("done")

    def _exit_check(self):
        from .backends.base import Check
        server_ip = ""
        if self.spec.kind == "link" and self.server_host:
            try:
                server_ip = socket.gethostbyname(self.server_host)
            except OSError:
                server_ip = ""
        seen = ""
        for _ in range(self.w.exit_retries):
            self.check_cancel()
            try:
                seen = self.h.pc_exit_ip() or ""
            except Exception:
                seen = ""
            if seen and (server_ip and seen == server_ip or (not server_ip and seen != self.baseline_ip)):
                break
            time.sleep(self.w.exit_pause)
        if not seen:
            return Check("chk.exit_none", False, False)
        if server_ip:
            return Check("chk.exit_server", seen == server_ip, True, {"ip": server_ip})
        if self.baseline_ip:
            ok = seen != self.baseline_ip
            hard = ok or getattr(self, "baseline_reliable", True)
            return Check("chk.exit_changed", ok, hard, {"old": self.baseline_ip, "new": seen})
        return Check("chk.exit_none", False, False)

    def st_snap_after(self):
        self.snap_after = take_snapshot(self.tr, self.s.root, self.rid, "after", self.log, info=self.info)
        return self.snap_after.name

    def st_report(self):
        from .report import write_job_report
        self.report_dir = write_job_report(self)
        return str(self.report_dir)

    # ---- rollback -------------------------------------------------
    def _auto_rollback(self):
        """Failure after VPN settings were written: put the previous VPN config back."""
        if not (self.snap_before and self.backend and self.expected):
            return
        if not self.snap_before.has(self.backend.package + ".uci"):
            self.log("   · nothing to roll back (the VPN package had no config before)")
            return
        try:
            self.reconnect(self.host, wait=10)
            restore_package_config(self.tr, self.snap_before, self.backend.package, self.log)
            self.tr.run(self.backend.apply_script(wait=15), timeout=60)
            self.log("   ↺ " + t("rollback.done"))
        except Exception as exc:
            self.log("   ⚠ " + t("rollback.failed") + f" ({exc})")
