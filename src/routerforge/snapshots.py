"""Snapshots: verified copies of a router's configuration, and rollback.

A snapshot is taken before EVERY change (setup, maintenance, migration) and contains:
  config.tar.gz   full `sysupgrade -b` archive (full restore)
  <pkg>.uci       raw /etc/config/<pkg> for forkop/podkop (fast, granular restore)
  uci-export.txt, packages.txt, info.txt
  <partition>.bin calibration partitions (Factory/ART/...) when readable
  manifest.json   hashes and metadata
Everything is verified by SHA-256 on the router vs. on the PC; if verification fails, nothing is changed."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import tarfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from .devices import PRELUDE
from .errors import StageError, TransportError
from .i18n import t
from .util import now, parse_kv, private_write, sh_quote, slugify, stamp_for_name

VPN_PACKAGES = ("forkop", "podkop")
ROUTER_BACKUP_KEEP = 10

BACKUP_PREP = PRELUDE + r'''
D=$R/tmp/rf-bk
rm -rf "$D"; mkdir -p "$D" || { echo "PREP_FAIL"; exit 1; }
if command -v sysupgrade >/dev/null 2>&1 && sysupgrade -b "$D/config.tar.gz" >/dev/null 2>&1; then
  echo "CFG_METHOD=sysupgrade"
else
  tar -czf "$D/config.tar.gz" -C "${R:-/}" etc/config etc/passwd etc/shadow etc/dropbear 2>/dev/null
  echo "CFG_METHOD=tar"
fi
[ -s "$D/config.tar.gz" ] && echo "FILE config.tar.gz"
uci export > "$D/uci-export.txt" 2>/dev/null; [ -s "$D/uci-export.txt" ] && echo "FILE uci-export.txt"
for P in @@PKGS@@; do
  [ -s "$R/etc/config/$P" ] && cp "$R/etc/config/$P" "$D/$P.uci" && echo "FILE $P.uci"
done
{ cat $R/etc/openwrt_release; echo; cat $R/tmp/sysinfo/model 2>/dev/null; cat $R/tmp/sysinfo/board_name 2>/dev/null; uname -a; date; } > "$D/info.txt" 2>&1
echo "FILE info.txt"
{ apk list -I 2>/dev/null || opkg list-installed 2>/dev/null; } > "$D/packages.txt"; [ -s "$D/packages.txt" ] && echo "FILE packages.txt"
# calibration / factory partitions (small ones only)
grep -iE '"(factory|art|caldata|cal_data|rf-eeprom|radio|bdinfo|boarddata)"' $R/proc/mtd 2>/dev/null | while IFS= read -r line; do
  dev=${line%%:*}
  name=$(echo "$line" | sed 's/^[^"]*"\([^"]*\)".*/\1/' | tr 'A-Z' 'a-z' | tr -c 'a-z0-9\n' '_')
  size=$((0x$(echo "$line" | awk '{print $2}')))
  [ "$size" -le 16777216 ] || continue
  if cat "$R/dev/$dev" > "$D/$name.bin" 2>/dev/null && [ -s "$D/$name.bin" ]; then echo "FILE $name.bin"; else rm -f "$D/$name.bin"; fi
done
# a copy that stays on the router itself (rollback without the PC)
BK="$R/etc/routerforge/backups/@@TAG@@"
if mkdir -p "$BK" 2>/dev/null && cp "$D/config.tar.gz" "$BK/" 2>/dev/null; then
  for P in @@PKGS@@; do [ -s "$D/$P.uci" ] && cp "$D/$P.uci" "$BK/"; done
  echo "ROUTER_BACKUP=$BK"
  ls -1dt $R/etc/routerforge/backups/*/ 2>/dev/null | tail -n +@@KEEP@@ | while read -r old; do rm -rf "$old"; done
fi
echo "PREP_OK"
'''

BACKUP_FETCH = PRELUDE + r'''
f="$R/tmp/rf-bk/@@NAME@@"
echo "SHA=$(sha256sum "$f" | cut -d' ' -f1)"
echo "SIZE=$(wc -c < "$f" | tr -d ' ')"
echo "B64BEGIN"
base64 "$f"
echo "B64END"
'''

BACKUP_CLEAN = PRELUDE + 'rm -rf "$R/tmp/rf-bk"\necho CLEAN\n'


@dataclass
class Snapshot:
    dir: Path
    manifest: dict = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.dir.name

    @property
    def files(self) -> dict:
        return self.manifest.get("files", {})

    @property
    def reason(self) -> str:
        return self.manifest.get("reason", "")

    @property
    def taken_at(self) -> str:
        return self.manifest.get("taken_at", "")

    def has(self, name: str) -> bool:
        return name in self.files and (self.dir / name).is_file()

    @classmethod
    def load(cls, path) -> "Snapshot":
        path = Path(path)
        m = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
        return cls(path, m)


def router_id_from(info: dict) -> str:
    mac = (info.get("MAC") or "").replace(":", "").lower()
    return slugify(mac or info.get("BOARD", "router"), "router")


def take_snapshot(tr, root, router_id, reason, log=lambda s: None, require=(), info=None) -> Snapshot:
    """Take and VERIFY a snapshot. Raises StageError on any failure of a required file."""
    ts = stamp_for_name()
    tag = f"{ts}_{slugify(reason, 'snapshot', 24)}"
    d = Path(root) / "snapshots" / router_id / tag
    d.mkdir(parents=True, exist_ok=True)
    script = (BACKUP_PREP.replace("@@PKGS@@", " ".join(VPN_PACKAGES)).replace("@@TAG@@", tag)
              .replace("@@KEEP@@", str(ROUTER_BACKUP_KEEP + 1)))
    code, out = tr.run(script, timeout=180)
    if code != 0 or "PREP_OK" not in out:
        raise StageError(t("snap.prep_fail"), out.strip()[-300:])
    files = [ln.split(None, 1)[1].strip() for ln in out.splitlines() if ln.startswith("FILE ")]
    if "config.tar.gz" not in files:
        raise StageError(t("snap.no_archive"))
    for need in require:
        if need not in files:
            raise StageError(t("snap.required_missing", name=need))
    kv = parse_kv(out)
    manifest = {"tag": tag, "reason": reason, "taken_at": now().isoformat(timespec="seconds"),
                "router_id": router_id, "method": kv.get("CFG_METHOD", ""), "files": {},
                "router_backup": kv.get("ROUTER_BACKUP", ""),
                "router": {k: (info or {}).get(k, "") for k in ("BOARD", "MODEL", "RELEASE", "MAC")}}
    for name in files:
        if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
            continue
        code, out2 = tr.run(BACKUP_FETCH.replace("@@NAME@@", name), timeout=240)
        kv2 = parse_kv(out2.split("B64BEGIN")[0])
        m = re.search(r"B64BEGIN\n(.*?)B64END", out2, re.S)
        if code != 0 or not m or "SHA" not in kv2:
            raise StageError(f"{name}: download from the router failed", out2.strip()[-200:])
        try:
            data = base64.b64decode(re.sub(r"\s+", "", m.group(1)))
        except Exception as exc:
            raise StageError(f"{name}: transfer corrupted ({exc})")
        if len(data) != int(kv2.get("SIZE", "-1")) or hashlib.sha256(data).hexdigest() != kv2["SHA"]:
            raise StageError(t("snap.hash", name=name))
        if not data and name == "config.tar.gz":
            raise StageError(t("snap.bad_archive"))
        private_write(d / name, data)
        manifest["files"][name] = {"sha256": kv2["SHA"], "bytes": len(data)}
        log(f"   {name}: {len(data)} B, sha256 {kv2['SHA'][:12]}… ✓")
    try:
        with tarfile.open(d / "config.tar.gz", "r:gz") as tf:
            names = {(m.name[2:] if m.name.startswith("./") else m.name): m for m in tf.getmembers()}
            net = names.get("etc/config/network")
            if net is None or net.size <= 0:
                raise StageError(t("snap.bad_archive"))
            manifest["config_members"] = len(names)
    except tarfile.TarError:
        raise StageError(t("snap.bad_archive"))
    private_write(d / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    tr.run(BACKUP_CLEAN, timeout=20)
    return Snapshot(d, manifest)


def list_snapshots(root, router_id=None) -> list:
    base = Path(root) / "snapshots"
    if not base.is_dir():
        return []
    dirs = [base / router_id] if router_id else [p for p in base.iterdir() if p.is_dir()]
    snaps = []
    for rd in dirs:
        for sd in (rd.iterdir() if rd.is_dir() else []):
            if (sd / "manifest.json").is_file():
                try:
                    snaps.append(Snapshot.load(sd))
                except (OSError, ValueError):
                    continue
    return sorted(snaps, key=lambda s: s.name, reverse=True)


def _upload_verified(tr, data: bytes, remote: str):
    tr.put_file(remote, data)
    code, out = tr.run(PRELUDE + f'echo "SHA=$(sha256sum "$R{remote}" | cut -d" " -f1)"\n', timeout=60)
    if parse_kv(out).get("SHA") != hashlib.sha256(data).hexdigest():
        raise StageError(t("fw.upload_mismatch"))


def restore_package_config(tr, snap: Snapshot, package: str, log=lambda s: None):
    """Fast rollback of one package (forkop/podkop) from `<pkg>.uci`. The caller restarts the service."""
    fname = f"{package}.uci"
    if not snap.has(fname):
        raise StageError(f"snapshot {snap.name} has no {fname}")
    data = (snap.dir / fname).read_bytes()
    if hashlib.sha256(data).hexdigest() != snap.files[fname]["sha256"]:
        raise StageError(f"{fname} in the snapshot is damaged (hash mismatch)")
    _upload_verified(tr, data, "/tmp/rf-restore.uci")
    code, out = tr.run(PRELUDE + f'''
cp "$R/etc/config/{package}" "$R/tmp/rf-pre-restore-{package}" 2>/dev/null
cp "$R/tmp/rf-restore.uci" "$R/etc/config/{package}" && echo RESTORED
rm -f "$R/tmp/rf-restore.uci"
''', timeout=30)
    if "RESTORED" not in out:
        raise StageError("could not write the restored config", out.strip()[-200:])
    log(f"   {package}: " + t("snap.restore_ok", name=snap.name))


def restore_full(tr, snap: Snapshot, log=lambda s: None):
    """Full restore via `sysupgrade -r` + reboot. The connection will drop - the caller reconnects."""
    if not snap.has("config.tar.gz"):
        raise StageError(f"snapshot {snap.name} has no config.tar.gz")
    data = (snap.dir / "config.tar.gz").read_bytes()
    if hashlib.sha256(data).hexdigest() != snap.files["config.tar.gz"]["sha256"]:
        raise StageError("config.tar.gz in the snapshot is damaged (hash mismatch)")
    _upload_verified(tr, data, "/tmp/rf-restore.tar.gz")
    code, out = tr.run(PRELUDE + 'sysupgrade -r "$R/tmp/rf-restore.tar.gz" >/dev/null 2>&1 && echo RESTORED_OK\n', timeout=60)
    if "RESTORED_OK" not in out:
        raise StageError("sysupgrade -r failed", out.strip()[-200:])
    tr.run(PRELUDE + "nohup sh -c 'sleep 2; reboot' >/dev/null 2>&1 &\nexit 0\n", timeout=15)
    log("   " + t("snap.restore_ok", name=snap.name) + " (reboot)")
