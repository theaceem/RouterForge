"""Command line interface: `routerforge <command>`. Run without arguments to open the GUI."""
from __future__ import annotations

import argparse
import getpass
import json
import subprocess
import sys
import tempfile
import urllib.request

from . import __version__, exclusions, links
from .backends.forkop import export_template
from .emulator import FakeRouter, make_image
from .errors import AuthError, StageError, TransportError
from .firmware import Catalog
from .i18n import set_language, t
from .maintenance import Session
from .scenario import Hooks, Job, JobParams, gen_password
from .settings import Settings, countries, timezones
from .snapshots import list_snapshots


def pc_exit_ip() -> str:
    try:
        with urllib.request.urlopen("https://api.ipify.org", timeout=6) as r:
            return r.read().decode().strip()
    except Exception:
        return ""


def renew_dhcp() -> None:
    if sys.platform == "win32":
        try:
            subprocess.run(["ipconfig", "/renew"], capture_output=True, timeout=20, creationflags=0x08000000)
        except Exception:
            pass


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="routerforge", description="OpenWrt + VPN on a router, with snapshots and rollback.")
    p.add_argument("--version", action="version", version=f"RouterForge {__version__}")
    p.add_argument("--lang", choices=["ru", "en"], help="interface language (default: from settings / system)")
    p.add_argument("--data-dir", help="where snapshots, reports and the journal go")
    p.add_argument("--demo", action="store_true", help="work against a built-in fake router (no hardware needed)")
    sub = p.add_subparsers(dest="cmd")

    def conn(sp):
        sp.add_argument("--host", default="")
        sp.add_argument("--password", default=None, help="router root password (default: empty / prompt)")

    s = sub.add_parser("setup", help="full setup of a router")
    conn(s)
    s.add_argument("--source", help="vless:// link or subscription URL")
    s.add_argument("--server", type=int, default=None, help="pick server N from the subscription (default: auto)")
    s.add_argument("--ssid")
    s.add_argument("--wifi-password")
    s.add_argument("--client", default="")
    s.add_argument("--firmware", default="", help="path to your own OpenWrt image instead of the catalog one")
    s.add_argument("--exclusions-file", help="extra domains that bypass the VPN (one per line)")
    s.add_argument("--passphrase", default="", help="encrypt the secrets file with this passphrase")
    s.add_argument("--yes", action="store_true", help="do not ask for confirmation")

    st = sub.add_parser("status", help="show router and VPN status")
    conn(st)
    sn = sub.add_parser("snapshots", help="list snapshots of the connected router")
    conn(sn)
    rb = sub.add_parser("rollback", help="roll back to a snapshot")
    conn(rb)
    rb.add_argument("snapshot", help="snapshot name (see `snapshots`) or 'latest'")
    rb.add_argument("--full", action="store_true", help="full restore (sysupgrade -r + reboot), not only the VPN config")
    v = sub.add_parser("vpn", help="change subscription / server")
    conn(v)
    v.add_argument("source")
    v.add_argument("--server", type=int, default=None)
    ex = sub.add_parser("exclusions", help="show or change the list of domains that bypass the VPN")
    conn(ex)
    ex.add_argument("action", choices=["show", "set", "add", "remove", "reset"])
    ex.add_argument("--file", help="file with domains (for set/add/remove)")
    ex.add_argument("domains", nargs="*")
    w = sub.add_parser("wifi", help="change Wi-Fi name/password")
    conn(w)
    w.add_argument("ssid")
    w.add_argument("password")
    up = sub.add_parser("update", help="update the VPN component (Forkop/Podkop)")
    conn(up)
    mg = sub.add_parser("migrate", help="Podkop -> Forkop")
    conn(mg)
    mg.add_argument("--source", default="")
    pr = sub.add_parser("probe", help="dump the router's VPN config (secrets redacted) / build a template from it")
    conn(pr)
    pr.add_argument("--export-template", choices=["subscription", "link"])
    m = sub.add_parser("models", help="search the OpenWrt model catalog")
    m.add_argument("query")
    fw = sub.add_parser("firmware", help="download and verify an image for a model")
    fw.add_argument("board", help="board id, e.g. xiaomi,mi-router-ax3000t")
    fw.add_argument("--version", default="")
    cfg = sub.add_parser("settings", help="show or change settings")
    cfg.add_argument("--set", nargs=2, metavar=("KEY", "VALUE"), action="append")
    cfg.add_argument("--country", help="country code (also sets timezone and exclusion preset)")
    sub.add_parser("countries", help="list country codes")
    sub.add_parser("timezones", help="list timezones")
    sub.add_parser("gui", help="open the graphical interface")
    return p


class Ctx:
    def __init__(self, args):
        self.s = Settings.load()
        if args.data_dir:
            self.s.data_dir = args.data_dir
        if args.lang:
            self.s.language = args.lang
        set_language(self.s.lang)
        self.demo = args.demo
        self.router = None
        if self.demo:
            self.router = FakeRouter(state="openwrt")
            if not args.data_dir:
                self.s.data_dir = tempfile.mkdtemp(prefix="rf-demo-")
            print(f"[demo] fake router, data in {self.s.root}")
            from .emulator import SRC  # noqa: F401
        self.args = args

    def factory(self):
        if self.router:
            return self.router.factory
        from .transport import make_paramiko_transport
        return make_paramiko_transport

    def passwords(self):
        pw = getattr(self.args, "password", None)
        return [pw] if pw is not None else [""]

    def session(self) -> Session:
        sess = Session(self.s, self.factory(), getattr(self.args, "host", ""), self.passwords(), log=print)
        try:
            return sess.open()
        except StageError as exc:
            if "password" in exc.msg.lower() and getattr(self.args, "password", None) is None and sys.stdin.isatty():
                self.args.password = getpass.getpass("Router root password: ")
                return Session(self.s, self.factory(), self.args.host, self.passwords(), log=print).open()
            raise

    def hooks(self) -> Hooks:
        if self.router:
            r = self.router
            return Hooks(pc_exit_ip=lambda: "203.0.113.50" if r.vpn_running() else "198.51.100.7", on_log=print)
        return Hooks(pc_exit_ip=pc_exit_ip, renew_dhcp=renew_dhcp, on_log=print)


def ask(prompt, default=""):
    v = input(f"{prompt}{f' [{default}]' if default else ''}: ").strip()
    return v or default


def pick_server(source_text, index):
    src = links.resolve_source(source_text)
    if src.kind == "subscription" and src.servers:
        for i, srv in enumerate(src.servers, 1):
            print(f"  {i:>2}. {srv.label}")
        if index is None and sys.stdin.isatty():
            raw = ask("Server number (0 = automatic, the router picks the fastest)", "0")
            index = int(raw) if raw.isdigit() else 0
        if index:
            return src.servers[index - 1].raw
    return ""


def cmd_setup(c: Ctx):
    a = c.args
    source = a.source or ask("VPN link or subscription URL")
    picked = pick_server(source, a.server)
    ssid = a.ssid or ask("Wi-Fi name (SSID)")
    wpw = a.wifi_password or ask("Wi-Fi password (8-63 characters, empty = generate)") or gen_password(12)
    custom = ""
    if a.exclusions_file:
        custom = open(a.exclusions_file, encoding="utf-8").read()
    if c.router and not source.startswith("http") is False:
        pass
    params = JobParams(source=source, server_mode="manual" if picked else "auto", picked_link=picked, ssid=ssid, wifi_password=wpw,
                       root_password=(a.password or ""), host=a.host, client=a.client, custom_exclusions=custom,
                       firmware_path=a.firmware, secrets_passphrase=a.passphrase)
    if not a.yes and sys.stdin.isatty():
        print(f"\nBackend: {c.s.backend} · Country: {c.s.country} · TZ: {c.s.timezone} · LAN: {c.s.lan_net}")
        if ask("Start? (y/n)", "y").lower() not in ("y", "yes", "д", "да"):
            return 1
    job = Job(c.s, params, c.factory(), c.hooks())
    res = job.execute()
    print(f"\nResult: {res['status'].upper()} in {res['seconds']}s")
    for w in job.warnings:
        print(f"  ⚠ {w}")
    if res["status"] in ("ok", "warn"):
        print(f"Files: {job.report_dir}")
        print(f"Wi-Fi: {ssid} / {wpw}")
    return 0 if res["status"] in ("ok", "warn") else 1


def redact(text: str) -> str:
    import re
    text = re.sub(r"(vless|vmess|trojan|ss|hysteria2|hy2|tuic)://\S+", r"\1://<redacted>", text, flags=re.I)
    return re.sub(r"(option\s+\w*(?:key|token|password|secret|uuid)\w*\s+)'[^']*'", r"\1'<redacted>'", text, flags=re.I)


def run(args) -> int:
    c = Ctx(args)
    cmd = args.cmd
    if cmd in (None, "gui"):
        from .gui.app import main as gui_main
        return gui_main()
    if cmd == "setup":
        return cmd_setup(c)
    if cmd == "countries":
        for code, i in sorted(countries().items()):
            print(f"{code}  {i['name']:<22} {i['tz']}")
        return 0
    if cmd == "timezones":
        print("\n".join(sorted(timezones())))
        return 0
    if cmd == "settings":
        if args.country:
            c.s.apply_country(args.country)
        for k, v in args.set or []:
            cur = getattr(c.s, k)
            setattr(c.s, k, type(cur)(v) if not isinstance(cur, (list, bool)) else (v.lower() in ("1", "true", "yes") if isinstance(cur, bool) else v.split(",")))
        if args.country or args.set:
            errs = c.s.validate()
            if errs:
                print("\n".join(errs))
                return 2
            print("saved:", c.s.save())
        print(json.dumps(c.s.to_dict(), indent=2, ensure_ascii=False))
        return 0
    if cmd == "models":
        cat = Catalog()
        ver = cat.default_version(c.s.openwrt_version)
        for m in cat.search(ver, args.query, 30):
            print(f"{m.id:<45} {m.target:<24} {m.title}")
        return 0
    if cmd == "firmware":
        cat = Catalog()
        ver = cat.default_version(args.version or c.s.openwrt_version)
        ref = cat.find_image(ver, args.board)
        print(cat.fetch(ref, c.s.root / "firmware" / ver, print))
        return 0
    with c.session() as m:
        if cmd == "status":
            print(json.dumps(m.status(), indent=2))
        elif cmd == "snapshots":
            for s in m.snapshots() or []:
                print(f"{s.name}   {s.reason:<18} {s.taken_at}")
            if not m.snapshots():
                print(t("snap.none"))
        elif cmd == "rollback":
            snaps = m.snapshots()
            snap = snaps[0] if args.snapshot == "latest" and snaps else next((x for x in snaps if x.name == args.snapshot), None)
            if not snap:
                print(t("snap.none"))
                return 1
            m.rollback(snap, full=args.full)
            print("done")
        elif cmd == "vpn":
            m.set_vpn(args.source, pick_server(args.source, args.server))
            print("done")
        elif cmd == "exclusions":
            cur = m.get_domains()
            extra = list(args.domains)
            if args.file:
                extra += exclusions.parse_domains(open(args.file, encoding="utf-8").read())[0]
            if args.action == "show":
                print("\n".join(cur))
            else:
                new = {"set": extra, "add": cur + [d for d in extra if d not in cur], "remove": [d for d in cur if d not in extra],
                       "reset": exclusions.build_list(c.s)}[args.action]
                m.set_exclusions(new)
                print(f"{len(new)} domains")
        elif cmd == "wifi":
            m.set_wifi(args.ssid, args.password)
            print("done")
        elif cmd == "update":
            m.update_backend()
            print("done")
        elif cmd == "migrate":
            m.migrate_podkop_to_forkop(args.source)
            print("done")
        elif cmd == "probe":
            b = m.need_backend()
            text = m.tr.run(f"uci export {b.package}\n", timeout=30)[1]
            if args.export_template:
                print(export_template(text, args.export_template, c.s.lan_net))
            else:
                print(redact(text))
    return 0


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except StageError as exc:
        print(f"✗ {exc.msg}" + (f"\n  → {exc.hint}" if exc.hint else ""), file=sys.stderr)
        return 1
    except (TransportError, AuthError, ValueError) as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
