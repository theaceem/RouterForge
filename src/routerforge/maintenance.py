"""Maintenance mode: change a router that is already set up - with a snapshot before every change
and automatic rollback if the VPN service does not come back."""
from __future__ import annotations

from contextlib import contextmanager
import re
import json
import shlex
from urllib.parse import quote

from . import exclusions, links, section_pause
from .backends import Backend, VpnSpec, detect_installed, get_backend
from .backends.base import make_hwid
from .devices import PRELUDE, read_info
from .errors import AuthError, StageError, TransportError
from .i18n import t
from .scenario import validate_wifi
from .settings import Settings
from .snapshots import Snapshot, list_snapshots, restore_full, restore_package_config, router_id_from, take_snapshot
from .util import parse_kv
from .wifi import wifi_script


class Session:
    HOSTS = ("192.168.50.1", "192.168.1.1", "192.168.0.1")
    apply_wait = 40       # seconds to wait for the VPN service after a change

    def __init__(self, settings: Settings, factory, host: str = "", passwords=("",), log=print):
        self.s, self.factory, self.log = settings, factory, log
        self.host, self.passwords = host, list(passwords)
        self.tr = None
        self.info: dict = {}
        self.backend: Backend | None = None

    # ---- connection -----------------------------------------------
    def open(self) -> "Session":
        hosts = [self.host] if self.host else []
        hosts += [h for h in (self.s.lan_ip, *self.HOSTS) if h not in hosts]
        last = None
        for h in hosts:
            try:
                self.tr = self.factory(h, self.passwords)
                self.host = h
                break
            except AuthError:
                raise StageError(t("err.auth", host=h), t("hint.auth"))
            except TransportError as exc:
                last = exc
        else:
            raise StageError(t("err.no_ssh"), f"{t('hint.no_ssh')} ({last})")
        self.info = read_info(self.tr)
        self.rid = router_id_from(self.info)
        self.backend = detect_installed(self.info, self.s)
        return self

    def close(self):
        if self.tr:
            self.tr.close()

    def __enter__(self):
        return self.open()

    def __exit__(self, *exc):
        self.close()

    def need_backend(self) -> Backend:
        if not self.backend:
            raise StageError(t("m.no_backend"))
        return self.backend

    # ---- safe changes ---------------------------------------------
    def snapshot(self, reason: str) -> Snapshot:
        return take_snapshot(self.tr, self.s.root, self.rid, reason, self.log, info=self.info)

    @contextmanager
    def change(self, reason: str):
        """Snapshot first; if anything inside fails, restore the VPN package config and restart it."""
        b = self.need_backend()
        snap = self.snapshot(reason)
        try:
            yield snap
        except Exception:
            if snap.has(b.package + ".uci"):
                try:
                    restore_package_config(self.tr, snap, b.package, self.log)
                    self.tr.run(b.apply_script(wait=15), timeout=60)
                    self.log("   ↺ " + t("rollback.done"))
                except Exception as exc:
                    self.log("   ⚠ " + t("rollback.failed") + f" ({exc})")
            raise

    def _apply_checked(self):
        b = self.need_backend()
        code, out = self.tr.run(b.apply_script(self.apply_wait), timeout=self.apply_wait + 60)
        if parse_kv(out).get("SERVICE") != "1":
            raise StageError(t("apply.fail"), t("hint.apply"))

    # ---- operations -----------------------------------------------
    def routing_sections(self):
        if self.need_backend().name != "forkop":
            raise StageError(t("pause.forkop_only"))
        return {"sections": section_pause.list_sections(self.tr), "host": self.host, "rid": self.rid}

    def change_section_pause(self, name, seconds):
        if self.need_backend().name != "forkop":
            raise StageError(t("pause.forkop_only"))
        self.snapshot("section-pause" if seconds is not None else "section-resume")
        # The same on-router transaction is used by manual and scheduled restoration.
        section_pause.change_section(self.tr, name, seconds)

    def clash_request(self, method, path, body=None):
        if self.need_backend().name != "forkop":
            raise StageError("Forkop Clash API is required")
        args = ["forkop", "clash_api", method, path]
        if body is not None:
            args.append(json.dumps(body, ensure_ascii=False))
        code, out = self.tr.run(PRELUDE + " ".join(map(shlex.quote, args)) + "\n", timeout=60)
        try:
            reply = json.loads(out.strip())
            if code != 0 or not 200 <= int(reply["status"]) < 300:
                raise ValueError()
            return json.loads(reply["body"]) if reply.get("body") else {}
        except (ValueError, KeyError, TypeError):
            raise StageError("Forkop Clash API request failed") from None

    def server_groups(self):
        proxies = self.clash_request("GET", "/proxies").get("proxies", {})
        return {name: {"current": p.get("now", ""), "members": p["all"]}
                for name, p in proxies.items()
                if isinstance(p, dict) and str(p.get("type", "")).lower() == "selector"
                and isinstance(p.get("all"), list) and p["all"]}

    def server_delay(self, name: str, timeout_ms: int = 3000) -> int | None:
        """Measure a proxy through Clash; unavailable proxies have no delay."""
        if not 100 <= timeout_ms <= 10000:
            raise ValueError("Invalid delay timeout")
        path = ("/proxies/" + quote(name, safe="") + "/delay?url="
                + quote("https://www.gstatic.com/generate_204", safe="")
                + "&timeout=" + str(timeout_ms))
        try:
            result = self.clash_request("GET", path)
        except StageError:
            return None
        delay = result.get("delay") if isinstance(result, dict) else None
        return delay if type(delay) is int and delay >= 0 else None

    def select_server(self, group, name):
        groups = self.server_groups()
        if group not in groups or name not in groups[group]["members"]:
            raise StageError("Server is no longer available in this group")
        previous = groups[group]["current"]
        if previous == name:
            return
        path = "/proxies/" + quote(group, safe="")
        try:
            self.clash_request("PUT", path, {"name": name})
            if self.server_groups().get(group, {}).get("current") != name:
                raise StageError("Could not verify the selected server")
        except Exception as exc:
            if not previous or previous not in groups[group]["members"]:
                raise StageError("Server switch failed; no previous server available for rollback") from exc
            try:
                self.clash_request("PUT", path, {"name": previous})
                if self.server_groups().get(group, {}).get("current") != previous:
                    raise StageError("Rollback verification failed")
            except Exception:
                raise StageError("Server switch failed; rollback could not be verified") from exc
            raise StageError("Server switch failed; previous server restored") from exc

    def set_subscription_schedule(self, interval: str):
        """Apply Forkop's native refresh interval to existing remote subscriptions."""
        if self.need_backend().name != "forkop":
            raise StageError("Subscription scheduling requires Forkop")
        if interval not in ("15m", "30m", "1h", "3h", "6h", "12h", "24h"):
            raise ValueError("Invalid subscription update interval")
        script = PRELUDE + r"""
set -e
count=0
for s in $(uci -q show forkop | sed -n 's/^forkop\.\([^.=]*\)=subscription_url$/\1/p'); do
    url=$(uci -q get "forkop.$s.url" || true)
    case "$url" in http://*|https://*) ;; *) continue ;; esac
    uci set "forkop.$s.subscription_update_enabled=1"
    uci set "forkop.$s.subscription_update_interval=INTERVAL"
    count=$((count + 1))
done
[ "$count" -gt 0 ] || exit 4
uci commit forkop
echo "RF_SCHEDULE:$count"
"""
        script = script.replace("INTERVAL", interval)
        with self.change("subscription-schedule"):
            code, out = self.tr.run(script, timeout=30)
            match = re.search(r"RF_SCHEDULE:(\d+)", out)
            if code != 0 or not match:
                raise StageError("Could not configure subscription schedule")
            self._apply_checked()
        return int(match.group(1))

    def _configured_remote_subscription_tags(self) -> list[str]:
        # Read the active generated configuration using Forkop's native command.
        # Extract tags on the router so subscription URLs and secrets are never returned.
        script = PRELUDE + r"""
forkop show_sing_box_config raw 2>/dev/null |
    jsonfilter -e '@.providers[@.type="remote"].tag' 2>/dev/null
"""
        code, out = self.tr.run(script, timeout=15)
        if code != 0:
            return []
        return [line for line in out.splitlines() if "/" in line and 0 < len(line) <= 1024
                and all(c.isprintable() for c in line)]

    def update_subscriptions(self) -> dict:
        """Refresh remote providers, including configured tags absent from the runtime list."""
        if self.need_backend().name != "forkop":
            raise StageError("Manual subscription refresh is currently supported for Forkop only")
        response = self.clash_request("GET", "/providers/proxies")
        providers = response.get("providers") if isinstance(response, dict) else None
        if not isinstance(providers, dict):
            raise StageError("Invalid Clash provider list")
        # Forkop's newer core reports remote subscriptions as "Remote";
        # older Clash-compatible versions report them as "HTTP".
        names = [name for name, info in providers.items()
                 if isinstance(info, dict) and str(info.get("vehicleType", "")).lower() in {"http", "remote"}]
        # As in the Forkop dashboard, use generated provider tags, not only
        # cached metadata. Do not send an update to a known local provider.
        names.extend(name for name in self._configured_remote_subscription_tags()
                     if name not in providers and name not in names)
        if not names:
            raise StageError(t("sub.no_remote"))
        updated, failed = 0, 0
        lines = []
        for name in names:
            try:
                self.clash_request("PUT", "/providers/proxies/" + quote(name, safe=""))
            except StageError:
                failed += 1
                lines.append("RF_FAILED:" + name)
            else:
                updated += 1
                lines.append("RF_UPDATED:" + name)
        return {"updated": updated, "failed": failed, "output": "\n".join(lines)}

    def current_vpn_source(self) -> str:
        """Read the active VPN link/subscription from the router's UCI configuration."""
        b = self.need_backend()
        if b.name == "podkop":
            script = PRELUDE + 'echo "RF_SOURCE_BEGIN"\nuci -q get podkop.main.proxy_string\necho "RF_SOURCE_END"\n'
        else:
            pkg = b.package
            script = PRELUDE + f"""
for s in $(uci -q show {pkg} 2>/dev/null | sed -n 's/^{pkg}\\.\\([^.=]*\\)=subscription_url$/\\1/p'); do
  v=$(uci -q get {pkg}.$s.url 2>/dev/null)
  if [ -n "$v" ]; then echo "RF_SOURCE_BEGIN"; printf '%s\\n' "$v"; echo "RF_SOURCE_END"; exit 0; fi
done
for s in $(uci -q show {pkg} 2>/dev/null | sed -n 's/^{pkg}\\.\\([^.=]*\\)=section$/\\1/p'); do
  action=$(uci -q get {pkg}.$s.action 2>/dev/null)
  if [ "$action" = "connection" ]; then
    v=$(uci -q get {pkg}.$s.proxy_string 2>/dev/null)
    if [ -n "$v" ]; then echo "RF_SOURCE_BEGIN"; printf '%s\\n' "$v"; echo "RF_SOURCE_END"; exit 0; fi
  fi
done
"""
        code, out = self.tr.run(script, timeout=30)
        match = re.search(r"RF_SOURCE_BEGIN\s*\n(.*?)\nRF_SOURCE_END", out, re.S)
        if code != 0 or not match or not match.group(1).strip():
            raise StageError("Could not read the active VPN link or subscription from the router")
        return match.group(1).strip()

    def status(self) -> dict:
        b = self.backend
        d = {"board": self.info.get("BOARD"), "model": self.info.get("MODEL"), "openwrt": self.info.get("RELEASE"),
             "backend": b.name if b else None, "host": self.host}
        if b:
            kv = parse_kv(self.tr.run(b.version_script() + PRELUDE + 'echo "SERVICE=$(pidof sing-box >/dev/null 2>&1 && echo 1 || echo 0)"\n', timeout=30)[1])
            d.update(version=kv.get("PKG_VER", ""), service_running=kv.get("SERVICE") == "1")
        return d

    def set_vpn(self, source_text: str, picked_link: str = "", custom_exclusions: str = ""):
        """Change the subscription / server. picked_link forces one server out of a subscription."""
        b = self.need_backend()
        src = links.resolve_source(source_text)
        kind, link = ("link", picked_link or src.value) if (picked_link or src.kind == "link") else ("subscription", "")
        target, exists = self._exclusion_target()
        domains = self.get_domains() or exclusions.build_list(self.s, custom_exclusions)
        host = links.parse_link(link).host if link else src.host
        if host and host not in domains and not host.replace(".", "").isdigit():
            domains.append(host)
        spec = VpnSpec(kind, link, src.value if kind == "subscription" else "", self.s.lan_net, domains, host,
                       model=self.info.get("MODEL", ""), release=self.info.get("RELEASE", ""),
                       hwid=make_hwid(self.info.get("MAC", ""), self.info.get("BOARD", "")),
                       exclusion_section=target if exists and target else "")
        script, expected = b.configure(spec)
        with self.change("set-vpn"):
            if "VPN_COMMITTED" not in self.tr.run(script, timeout=60)[1]:
                raise StageError(t("vpn.write_fail"))
            self._apply_checked()
            bad = self._readback_bad(expected)
            if bad:
                raise StageError(t("verify.bad", items=", ".join(bad)))

    def _readback_bad(self, expected: dict):
        b = self.need_backend()
        kv = parse_kv(self.tr.run(b.verify_script(expected), timeout=40)[1])
        from .backends.base import cfg_label, want_hash
        return [k for k, v in expected.items() if kv.get(cfg_label(k)) != want_hash(v)]

    def _exclusion_target(self):
        """Which section carries the exclusion list on THIS router -> (name | None, exists).
        Connection + bypass sections already there -> the bypass one. Only connection -> a new
        'Section 2' set to bypass has to be created. None = the backend's fixed section (Podkop)."""
        b = self.need_backend()
        script = b.sections_script()
        if not script:
            return None, True
        return b.pick_exclusion_section(b.parse_sections(self.tr.run(script, timeout=30)[1]))

    def _read_domains(self, target, exists) -> list:
        b = self.need_backend()
        if not exists:
            return []                      # no bypass section yet, so nothing is excluded
        return b.parse_domains(self.tr.run(b.get_domains_script(target), timeout=30)[1])

    def get_domains(self) -> list:
        return self._read_domains(*self._exclusion_target())

    def exclusion_state(self) -> dict:
        """For the GUI dialog: the list, the section it lives in, and whether that section is yet to be created."""
        b = self.need_backend()
        target, exists = self._exclusion_target()
        return {"domains": self._read_domains(target, exists), "section": target or b.domains_location()[0],
                "exists": exists, "label": getattr(b, "NEW_SECTION_LABEL", "")}

    def set_exclusions(self, domains: list):
        b = self.need_backend()
        target, exists = self._exclusion_target()
        if not exists:
            self.log(f"   + no bypass section found, creating '{b.NEW_SECTION_LABEL}' ({target}) set to bypass")
        with self.change("set-exclusions"):
            script = b.set_domains_script(domains, target, create=not exists)
            if "DOMAINS_COMMITTED" not in self.tr.run(script, timeout=60)[1]:
                raise StageError(t("vpn.write_fail"))
            self._apply_checked()
            if sorted(self.get_domains()) != sorted(domains):
                raise StageError(t("verify.bad", items="exclusions"))

    def set_wifi(self, ssid: str, password: str, country: str = ""):
        validate_wifi(ssid, password)
        self.snapshot("set-wifi")
        out = self.tr.run(wifi_script(country or self.s.country, ssid, password), timeout=40)[1]
        if "WIFI_COMMITTED" not in out:
            raise StageError(t("wifi.write_fail"), out.strip()[-200:])
        self.tr.run(PRELUDE + "wifi reload >/dev/null 2>&1\n", timeout=60)

    def update_backend(self):
        b = self.need_backend()
        with self.change("update-backend"):
            out = self.tr.run(b.install_script(self.s.install_ref), timeout=900, on_line=lambda ln: self.log("   · " + ln[:140]))[1]
            if parse_kv(out).get("INSTALLED") != "1":
                raise StageError(t("inst.failed", name=b.name))
            self._apply_checked()

    # ---- snapshots ------------------------------------------------
    def snapshots(self) -> list:
        return list_snapshots(self.s.root, self.rid)

    def rollback(self, snap: Snapshot, full: bool = False):
        """Config-only rollback restores the VPN package; full rollback restores everything (reboots)."""
        b = self.backend
        if snap.manifest.get("router_id") and snap.manifest["router_id"] != self.rid:
            raise StageError(t("snap.other_router"))
        self.snapshot("before-rollback")
        if full:
            restore_full(self.tr, snap, self.log)
            return
        if not b:
            raise StageError(t("m.no_backend"))
        restore_package_config(self.tr, snap, b.package, self.log)
        self._apply_checked()

    # ---- migration ------------------------------------------------
    def migrate_podkop_to_forkop(self, source_text: str = "", picked_link: str = ""):
        """Podkop -> Forkop. Podkop's server link and exclusions are carried over unless a new source is given."""
        if not self.info.get("PODKOP") == "1":
            raise StageError("Podkop is not installed on this router")
        old = get_backend("podkop", self.s)
        old_link = self.tr.run(PRELUDE + "uci -q get podkop.main.proxy_string\n")[1].strip()
        old_domains = old.parse_domains(self.tr.run(old.get_domains_script())[1])
        snap = self.snapshot("before-migration")
        new = get_backend("forkop", self.s)
        try:
            self.tr.run(PRELUDE + "$R/etc/init.d/podkop stop >/dev/null 2>&1; $R/etc/init.d/podkop disable >/dev/null 2>&1\n")
            out = self.tr.run(new.install_script(self.s.install_ref), timeout=900, on_line=lambda ln: self.log("   · " + ln[:140]))[1]
            if parse_kv(out).get("INSTALLED") != "1":
                raise StageError(t("inst.failed", name="forkop"))
            src = links.resolve_source(source_text or old_link)
            kind, link = ("link", picked_link or src.value) if (picked_link or src.kind == "link") else ("subscription", "")
            spec = VpnSpec(kind, link, src.value if kind == "subscription" else "", self.s.lan_net, old_domains or exclusions.build_list(self.s))
            script, expected = new.configure(spec)
            if "VPN_COMMITTED" not in self.tr.run(script, timeout=60)[1]:
                raise StageError(t("vpn.write_fail"))
            self.backend = new
            self._apply_checked()
            if self._readback_bad(expected):
                raise StageError(t("verify.bad", items="forkop config"))
        except Exception:
            self.tr.run(PRELUDE + "$R/etc/init.d/forkop stop >/dev/null 2>&1; $R/etc/init.d/forkop disable >/dev/null 2>&1\n")
            if snap.has("podkop.uci"):
                restore_package_config(self.tr, snap, "podkop", self.log)
            self.tr.run(PRELUDE + "$R/etc/init.d/podkop enable >/dev/null 2>&1; $R/etc/init.d/podkop restart >/dev/null 2>&1\n")
            self.backend = old
            self.log("   ↺ Podkop restored")
            raise
