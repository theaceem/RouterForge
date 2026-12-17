"""A fake OpenWrt router for tests and the --demo mode.

It is NOT a mock of our own functions: the real shell scripts run on the local `sh` against a
directory tree that looks like an OpenWrt root (RF_ROOT), with small shims for `uci`, `sysupgrade`,
`apk`, `wget`, `passwd`, `wifi`, ... on PATH. If a script has a quoting bug, a typo in a path or a
wrong exit-code assumption, it fails here the same way it would on a router."""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
import time
from pathlib import Path

from .errors import AuthError, TransportError

SRC = str(Path(__file__).resolve().parent.parent)

UCI_SHIM = r'''#!/usr/bin/env python3
import os, re, sys
sys.path.insert(0, os.environ["EMU_SRC"])
from routerforge.backends.uci_template import parse_uci, UciSection
ROOT = os.environ["RF_ROOT"]; CFG = os.path.join(ROOT, "etc", "config")
args = sys.argv[1:]; quiet = False
while args and args[0].startswith("-"):
    quiet = quiet or args[0] == "-q"; args = args[1:]
def die(msg="Entry not found"):
    if not quiet: sys.stderr.write("uci: %s\n" % msg)
    sys.exit(1)
def load(pkg):
    p = os.path.join(CFG, pkg)
    if not os.path.isfile(p): die()
    return parse_uci(open(p, encoding="utf-8").read())
def q(v):
    if "'" in v and '"' not in v: return '"%s"' % v
    return "'%s'" % v
def save(pkg, secs):
    out = []
    for s in secs:
        out.append("config %s%s" % (s.type, (" '%s'" % s.name) if s.name else ""))
        for k, key, val in s.items: out.append("\t%s %s %s" % (k, key, q(val)))
        out.append("")
    open(os.path.join(CFG, pkg), "w", encoding="utf-8").write("\n".join(out))
def find(secs, name):
    m = re.fullmatch(r"@([\w-]+)\[(-?\d+)\]", name)
    if m:
        same = [s for s in secs if s.type == m.group(1)]
        i = int(m.group(2))
        try: return same[i]
        except IndexError: return None
    return next((s for s in secs if s.name == name), None)
def split(path):
    parts = re.match(r"^([\w-]+)(?:\.(@[\w-]+\[-?\d+\]|[\w-]+))?(?:\.([\w-]+))?$", path)
    if not parts: die("Invalid argument")
    return parts.groups()
def getval(s, opt):
    vals = [v for k, key, v in s.items if key == opt]
    return None if not vals else " ".join(vals)
def display_name(secs, s):
    if s.name: return s.name
    same = [x for x in secs if x.type == s.type]
    return "@%s[%d]" % (s.type, same.index(s))
cmd = args[0] if args else ""
if cmd == "get":
    pkg, sec, opt = split(args[1]); secs = load(pkg)
    if sec is None: die()
    s = find(secs, sec)
    if s is None: die()
    if opt is None: print(s.type); sys.exit(0)
    v = getval(s, opt)
    if v is None: die()
    print(v)
elif cmd == "set":
    path, _, val = args[1].partition("=")
    pkg, sec, opt = split(path)
    secs = load(pkg)
    s = find(secs, sec) if sec else None
    if opt is None:
        if s is None:
            s = UciSection(val, sec); secs.append(s)
        else: s.type = val
    else:
        if s is None: die()
        s.items = [it for it in s.items if it[1] != opt]
        s.items.append(("option", opt, val))
    save(pkg, secs)
elif cmd == "add_list":
    path, _, val = args[1].partition("=")
    pkg, sec, opt = split(path); secs = load(pkg); s = find(secs, sec)
    if s is None or opt is None: die()
    s.items.append(("list", opt, val)); save(pkg, secs)
elif cmd == "delete":
    pkg, sec, opt = split(args[1]); secs = load(pkg)
    s = find(secs, sec) if sec else None
    if s is None: die()
    if opt is None: secs.remove(s)
    else:
        if getval(s, opt) is None: die()
        s.items = [it for it in s.items if it[1] != opt]
    save(pkg, secs)
elif cmd == "add":
    pkg, typ = args[1], args[2]; secs = load(pkg)
    name = "cfg%06x" % (abs(hash((pkg, len(secs), typ))) % 0xFFFFFF)
    secs.append(UciSection(typ, name)); save(pkg, secs); print(name)
elif cmd in ("commit", "revert"): pass
elif cmd == "changes":
    fixture = os.path.join(os.environ["RF_ROOT"], "emu", "uci-changes-" + args[1])
    if os.path.isfile(fixture): print(open(fixture, encoding="utf-8").read())
elif cmd in ("show", "export"):
    pkgs = [args[1]] if len(args) > 1 else sorted(os.listdir(CFG))
    for pkg in pkgs:
        secs = load(pkg)
        if cmd == "export":
            print("package %s\n" % pkg)
            for s in secs:
                print("config %s%s" % (s.type, (" '%s'" % s.name) if s.name else ""))
                for k, key, v in s.items: print("\t%s %s %s" % (k, key, q(v)))
                print()
            continue
        for s in secs:
            n = display_name(secs, s); print("%s.%s=%s" % (pkg, n, s.type))
            opts = {}
            for k, key, v in s.items: opts.setdefault(key, []).append(v)
            for key, vals in opts.items(): print("%s.%s.%s=%s" % (pkg, n, key, " ".join("'%s'" % v for v in vals)))
else: die("Unknown command")
'''

SYSUPGRADE_SHIM = r'''#!/usr/bin/env python3
import json, os, sys, tarfile, time, shutil, uuid
sys.path.insert(0, os.environ["EMU_SRC"])
from routerforge import emulator
ROOT = os.environ["RF_ROOT"]; ST = os.path.join(ROOT, "emu", "state.json")
st = json.load(open(ST))

def save_state():
    # Publish a complete state file atomically so concurrent readers never see an empty JSON file.
    tmp = ST + "." + str(os.getpid()) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, ST)

a = sys.argv[1:]
if a[:1] == ["-T"]:
    head = open(a[1], "rb").read(256).split(b"\n")[0].decode(errors="ignore")
    ok = head.startswith("FAKEFW:") and head.split(":")[1] == st["board"] and not st.get("reject_image")
    print("Image check passed" if ok else "Image metadata not valid"); sys.exit(0 if ok else 1)
if a[:1] == ["-b"]:
    with tarfile.open(a[1], "w:gz") as tf:
        for rel in ("etc/config", "etc/passwd", "etc/shadow"):
            p = os.path.join(ROOT, rel)
            if os.path.exists(p): tf.add(p, arcname=rel)
    sys.exit(0)
if a[:1] == ["-r"]:
    with tarfile.open(a[1], "r:gz") as tf: tf.extractall(ROOT)
    sys.exit(0)
if a[:1] == ["-n"]:
    head = open(a[1], "rb").read(256).split(b"\n")[0].decode().split(":")
    st["reboot_until"] = time.time() + 60            # "rebooting" while the tree is rewritten
    save_state()
    st["state"] = "openwrt"; st["release"] = head[2]; st["root_pw"] = ""
    st["boot_id"] = str(uuid.uuid4())
    emulator.write_tree(ROOT, st, fresh=True)
    st["reboot_until"] = time.time() + st.get("reboot_secs", 1.0)
    save_state()
    sys.exit(0)
sys.exit(2)
'''


FORKOP_SHIM = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
from urllib.parse import unquote

root = Path(os.environ["RF_ROOT"])
args = sys.argv[1:]
if len(args) != 3 or args[0] != "clash_api":
    sys.exit("Unsupported forkop command")
if not (root / "run/sing-box").exists():
    sys.exit("Clash API unavailable")
method, path = args[1:]
fixture = root / "emu/providers.json"
providers = json.loads(fixture.read_text()) if fixture.exists() else {}
prefix = "/providers/proxies/"
if method == "GET" and path == "/providers/proxies":
    status, body = 200, json.dumps({"providers": providers})
elif method == "PUT" and path.startswith(prefix) and path[len(prefix):] and "/" not in path[len(prefix):]:
    name = unquote(path[len(prefix):])
    status, body = (204, "") if name in providers else (404, '{"message":"not found"}')
    if status == 204:
        with (root / "emu/provider_refreshes.jsonl").open("a") as log:
            log.write(json.dumps(name) + "\n")
else:
    sys.exit("Clash API request is not allowlisted")
print(json.dumps({"status": status, "body": body}))
'''


def _sh(name, body):
    return name, "#!/bin/sh\n" + body


SHIMS = dict([
    _sh("pidof", '[ -f "$RF_ROOT/run/$1" ]\n'),
    _sh("wifi", '''case "$1" in
 status) for r in $(uci show wireless | sed -n 's/^wireless\\.\\([^.=]*\\)=wifi-device$/\\1/p'); do
   [ "$(uci -q get wireless.$r.disabled)" = "1" ] && echo '"up": false' || echo '"up": true'; done ;;
esac
exit 0
'''),
    _sh("apk", '[ "$1" = list ] && [ -f "$RF_ROOT/var/pkgs" ] && cat "$RF_ROOT/var/pkgs"\nexit 0\n'),
    _sh("nslookup", 'grep -q net_down "$RF_ROOT/emu/flags" 2>/dev/null && exit 1\nexit 0\n'),
    _sh("passwd", 'read a; read b; [ "$a" = "$b" ] && [ -n "$a" ] || exit 1\nprintf %s "$a" > "$RF_ROOT/emu/root_pw"\nexit 0\n'),
    _sh("reboot", 'exit 0\n'),
    _sh("ifstatus", 'echo \'{"ipv4-address":[{"address":"203.0.113.10"}]}\'\n'),
    _sh("jsonfilter", 'echo 203.0.113.10\n'),
    _sh("df", 'FREE=$(cat "$RF_ROOT/emu/free_kb" 2>/dev/null || echo 90000)\necho "Filesystem 1K-blocks Used Available Use% Mounted"\necho "overlay 100000 10000 $FREE 10% /overlay"\n'),
    _sh("date", '''if [ "$1" = "-u" ] && [ "$2" = "-s" ]; then exit 0; fi
exec /bin/date "$@"
'''),
    _sh("wget", '''out=""; url=""
while [ $# -gt 0 ]; do case "$1" in -O) out="$2"; shift 2;; -q) shift;; -T) shift 2;; *) url="$1"; shift;; esac; done
grep -q net_down "$RF_ROOT/emu/flags" 2>/dev/null && exit 1
grep -q github_down "$RF_ROOT/emu/flags" 2>/dev/null && exit 1
case "$url" in *forkop*) P=forkop;; *podkop*) P=podkop;; *) exit 1;; esac
cat > "$out" <<EOS
echo "installing $P"
sleep 0.2
mkdir -p \\$RF_ROOT/etc/init.d \\$RF_ROOT/var \\$RF_ROOT/etc/rc.d
cat > \\$RF_ROOT/etc/init.d/$P <<'EOI'
#!/bin/sh
P=\\$(basename \\$0)
cond() { v=\\$(uci show \\$P 2>/dev/null | sed -n "s/^\\$P\\\\.[^.]*\\\\.url='\\\\(.*\\\\)'\\$/\\\\1/p" | head -n1); [ -n "\\$v" ] || v=\\$(uci -q get \\$P.main.proxy_string); [ -n "\\$v" ] && case "\\$v" in *BROKEN*) return 1;; esac; [ -n "\\$v" ] && ! grep -q forkop_broken "\\$RF_ROOT/emu/flags" 2>/dev/null; }
case "\\$1" in
 enable) touch \\$RF_ROOT/etc/rc.d/S99\\$P;;
 disable) rm -f \\$RF_ROOT/etc/rc.d/S99\\$P;;
 restart|start|reload) mkdir -p \\$RF_ROOT/run; rm -f \\$RF_ROOT/run/sing-box; cond && touch \\$RF_ROOT/run/sing-box;;
 stop) rm -f \\$RF_ROOT/run/sing-box;;
esac
exit 0
EOI
chmod +x \\$RF_ROOT/etc/init.d/$P
[ -f \\$RF_ROOT/etc/config/$P ] || printf "config settings 'settings'\\n\\toption dns_type 'doh'\\n\\nconfig section 'main'\\n\\toption connection_type 'proxy'\\n" > \\$RF_ROOT/etc/config/$P
echo "$P-1.2.3-r1" >> \\$RF_ROOT/var/pkgs
echo "installed $P"
EOS
exit 0
'''),
])
for _n in ("network", "dnsmasq", "system", "sysntpd", "firewall"):
    pass

DEFAULT_NETWORK = "config interface 'loopback'\n\toption device 'lo'\n\toption proto 'static'\n\toption ipaddr '127.0.0.1'\n\nconfig interface 'lan'\n\toption device 'br-lan'\n\toption proto 'static'\n\toption ipaddr '192.168.1.1'\n\toption netmask '255.255.255.0'\n\nconfig interface 'wan'\n\toption device 'wan'\n\toption proto 'dhcp'\n"
DEFAULT_SYSTEM = "config system\n\toption hostname 'OpenWrt'\n\toption timezone 'UTC'\n\nconfig timeserver 'ntp'\n\toption enabled '1'\n"


def wireless_default(n_radios: int) -> str:
    out = []
    for i in range(n_radios):
        band = "2g" if i == 0 else "5g"
        out.append(f"config wifi-device 'radio{i}'\n\toption type 'mac80211'\n\toption band '{band}'\n\toption disabled '1'\n")
        out.append(f"config wifi-iface 'default_radio{i}'\n\toption device 'radio{i}'\n\toption network 'lan'\n\toption mode 'ap'\n\toption ssid 'OpenWrt'\n\toption encryption 'none'\n")
    return "\n".join(out)


def write_tree(root, st, fresh=False):
    """Create/refresh the directory tree that looks like an OpenWrt root."""
    root = Path(root)
    for d in ("etc/config", "etc/init.d", "etc/rc.d", "tmp/sysinfo", "proc/sys/kernel/random", "sys/class/net/br-lan",
              "dev", "run", "var", "usr/lib", "emu", "overlay"):
        (root / d).mkdir(parents=True, exist_ok=True)
    (root / "etc/rc.common").write_text('''#!/bin/sh
# Fake procd registration; tests drive the periodic worker explicitly.
case "$2" in
 enable) touch "$RF_ROOT/etc/rc.d/S98routerforge_section_pause";;
 start) touch "$RF_ROOT/run/routerforge_section_pause";;
 running) test -f "$RF_ROOT/run/routerforge_section_pause";;
 *) exit 2;;
esac
''', encoding="utf-8")
    if fresh:
        shutil.rmtree(root / "etc/config"); (root / "etc/config").mkdir()
        shutil.rmtree(root / "etc/init.d"); (root / "etc/init.d").mkdir()
        shutil.rmtree(root / "etc/rc.d"); (root / "etc/rc.d").mkdir()
        shutil.rmtree(root / "etc/routerforge", ignore_errors=True)
        for f in ("var/pkgs", "run/sing-box", "emu/root_pw", "emu/providers.json", "emu/provider_refreshes.jsonl"):
            (root / f).unlink(missing_ok=True)
    openwrt = st["state"] in ("openwrt", "initramfs")
    if openwrt:
        (root / "etc/openwrt_release").write_text(f"DISTRIB_RELEASE='{st['release']}'\nDISTRIB_TARGET='{st['target']}'\nDISTRIB_ARCH='{st['arch']}'\n")
        (root / "tmp/sysinfo/board_name").write_text(st["board"] + "\n")
        (root / "tmp/sysinfo/model").write_text(st["model"] + "\n")
        (root / "etc/xiaoqiang_version").unlink(missing_ok=True)
        if not (root / "etc/config/network").exists():
            (root / "etc/config/network").write_text(DEFAULT_NETWORK)
            (root / "etc/config/system").write_text(DEFAULT_SYSTEM)
            (root / "etc/config/wireless").write_text(wireless_default(st["radios"]))
            (root / "etc/config/dhcp").write_text("config dnsmasq\n\toption domainneeded '1'\n")
        for n in ("network", "dnsmasq", "system", "sysntpd", "firewall"):
            p = root / "etc/init.d" / n
            p.write_text("#!/bin/sh\nexit 0\n"); p.chmod(0o755)
        (root / "etc/passwd").write_text("root:x:0:0:root:/root:/bin/ash\n")
        (root / "etc/shadow").write_text("root::0:0:99999:7:::\n")
    else:
        (root / "etc/xiaoqiang_version").write_text("1.0.0\n")
        for f in ("etc/openwrt_release", "tmp/sysinfo/board_name"):
            (root / f).unlink(missing_ok=True)
    (root / "proc/mounts").write_text(("rootfs / rootfs rw 0 0\n" if st["state"] == "initramfs" else "overlayfs:/overlay / overlay rw 0 0\n"))
    (root / "proc/meminfo").write_text(f"MemTotal:       {st['mem_kb']} kB\n")
    (root / "proc/mtd").write_text('mtd0: 00100000 00020000 "bl2"\nmtd1: 00040000 00020000 "Factory"\nmtd2: 04000000 00020000 "ubi"\n')
    (root / "dev/mtd1").write_bytes(b"\x00CALIBRATION-DATA" * 4096)
    (root / "proc/sys/kernel/random/boot_id").write_text(st["boot_id"] + "\n")
    (root / "sys/class/net/br-lan/address").write_text(st["mac"] + "\n")
    (root / "emu/free_kb").write_text(str(st["free_kb"]))
    (root / "emu/flags").touch()


def make_image(board: str, release: str = "25.12.6", size: int = 5 * 1024 * 1024) -> bytes:
    head = f"FAKEFW:{board}:{release}\n".encode()
    return head + b"\x5a" * (size - len(head))


class LocalTransport:
    """Runs scripts on the local sh inside the fake root. Same interface as ParamikoTransport."""

    def __init__(self, router: "FakeRouter"):
        self.r = router

    def run(self, script, timeout=60, on_line=None):
        try:
            p = subprocess.run(["sh", "-s"], input=script, capture_output=True, text=True, timeout=timeout, env=self.r.env(), cwd=self.r.root)
        except subprocess.TimeoutExpired:
            return 124, "[command timed out]"
        out = (p.stdout or "") + (p.stderr or "")
        if on_line:
            for ln in out.splitlines():
                if ln.strip():
                    on_line(ln)
        return p.returncode, out

    def put_file(self, remote_path, data, on_progress=None):
        dest = self.r.root / remote_path.lstrip("/")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        if on_progress:
            on_progress(len(data), len(data))

    def close(self):
        pass


class FakeRouter:
    def __init__(self, workdir=None, board="xiaomi,mi-router-ax3000t", model="Xiaomi Mi Router AX3000T",
                 state="openwrt", release="25.12.6", mem_kb=240000, free_kb=90000, radios=2, root_pw="",
                 target="mediatek/filogic", arch="aarch64_cortex-a53", mac="aa:bb:cc:dd:ee:01", reboot_secs=1.0):
        self.root = Path(workdir or tempfile.mkdtemp(prefix="rf-fake-"))
        self.bin = self.root.parent / (self.root.name + "-bin")
        self.st = dict(board=board, model=model, state=state, release=release, mem_kb=mem_kb, free_kb=free_kb,
                       radios=radios, target=target, arch=arch, mac=mac, reboot_secs=reboot_secs,
                       boot_id="boot-0001", reboot_until=0, root_pw=root_pw)
        write_tree(self.root, self.st)
        self._write_shims()
        self._save()

    # ---- state ----------------------------------------------------
    def _save(self):
        (self.root / "emu/state.json").write_text(json.dumps(self.st))

    def _load(self):
        self.st = json.loads((self.root / "emu/state.json").read_text())
        pw = self.root / "emu/root_pw"
        if pw.exists():
            self.st["root_pw"] = pw.read_text()

    def set_flag(self, name, on=True):
        f = self.root / "emu/flags"
        flags = set(f.read_text().split())
        (flags.add if on else flags.discard)(name)
        f.write_text("\n".join(sorted(flags)))

    def set(self, **kw):
        self._load()
        self.st.update(kw)
        self._save()
        (self.root / "emu/free_kb").write_text(str(self.st["free_kb"]))
        (self.root / "proc/meminfo").write_text(f"MemTotal:       {self.st['mem_kb']} kB\n")

    def _write_shims(self):
        self.bin.mkdir(parents=True, exist_ok=True)
        files = dict(SHIMS)
        files["forkop"] = FORKOP_SHIM
        files["uci"], files["sysupgrade"] = UCI_SHIM, SYSUPGRADE_SHIM
        for name, body in files.items():
            p = self.bin / name
            p.write_text(body)
            p.chmod(p.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

    def env(self):
        e = dict(os.environ)
        e.update(PATH=f"{self.bin}{os.pathsep}{e['PATH']}", RF_ROOT=str(self.root), EMU_SRC=SRC, PYTHONPATH=SRC)
        return e

    # ---- the "network" --------------------------------------------
    def lan_ip(self) -> str:
        p = self.root / "etc/config/network"
        text = p.read_text() if p.exists() else ""
        import re
        m = re.search(r"config interface 'lan'.*?option ipaddr '([^']+)'", text, re.S)
        return m.group(1) if m else "192.168.1.1"

    def factory(self, host, passwords):
        self._load()
        if time.time() < self.st.get("reboot_until", 0):
            raise TransportError("connection refused (rebooting)")
        if host != self.lan_ip():
            raise TransportError(f"{host} unreachable")
        if self.st["root_pw"] and self.st["root_pw"] not in passwords:
            raise AuthError("password rejected")
        return LocalTransport(self)

    # ---- helpers for tests ----------------------------------------
    def uci(self, *args) -> str:
        p = subprocess.run(["uci", *args], capture_output=True, text=True, env=self.env())
        return p.stdout.strip()

    def vpn_running(self) -> bool:
        return (self.root / "run/sing-box").exists()
