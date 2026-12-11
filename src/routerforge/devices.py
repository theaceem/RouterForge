"""Device detection, profiles and capability checks.

Any OpenWrt router is accepted ("generic" profile) as long as it passes the capability
checks derived from the Forkop requirements (OpenWrt >= 24.10, >= 128 MB RAM, 18+ MB free
flash). Models we tested on real hardware live in data/devices/*.json with status
"verified" and may carry extra knowledge (pinned hashes, stock-firmware recipes)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .errors import StageError
from .i18n import t
from .settings import DATA
from .util import parse_kv, version_tuple

MIN_OPENWRT = (24, 10)
RAM_HARD_KB, RAM_REC_KB = 100_000, 230_000        # 128 MB boards report ~115-125 MB
FLASH_HARD_KB, FLASH_REC_KB = 18 * 1024, 38 * 1024  # from the Forkop README

PRELUDE = 'R="${RF_ROOT:-}"\n'

DETECT_SCRIPT = PRELUDE + r'''
echo "BOARD=$(cat $R/tmp/sysinfo/board_name 2>/dev/null)"
echo "MODEL=$(cat $R/tmp/sysinfo/model 2>/dev/null)"
# NB: sourcing a missing file aborts a POSIX sh script, so test first
[ -f $R/etc/openwrt_release ] && . $R/etc/openwrt_release
echo "RELEASE=$DISTRIB_RELEASE"
echo "TARGET=$DISTRIB_TARGET"
echo "ARCH=$DISTRIB_ARCH"
echo "KERNEL=$(uname -r)"
if command -v apk >/dev/null 2>&1; then echo "PKGMGR=apk"; elif command -v opkg >/dev/null 2>&1; then echo "PKGMGR=opkg"; else echo "PKGMGR="; fi
echo "FREE_KB=$(df -k $R/overlay 2>/dev/null | awk 'NR==2{print $4}')"
echo "MEM_KB=$(awk '/^MemTotal:/{print $2}' $R/proc/meminfo 2>/dev/null)"
[ -x $R/etc/init.d/podkop ] && echo "PODKOP=1" || echo "PODKOP=0"
[ -x $R/etc/init.d/forkop ] && echo "FORKOP=1" || echo "FORKOP=0"
echo "LANIP=$(uci -q get network.lan.ipaddr | head -n1)"
echo "MAC=$(cat $R/sys/class/net/br-lan/address 2>/dev/null)"
echo "NOW=$(date +%s)"
echo "ROOTFS=$(awk '$2=="/"{t=$3} END{print t}' $R/proc/mounts 2>/dev/null)"
[ -f $R/etc/openwrt_release ] && echo "OPENWRT=1" || echo "OPENWRT=0"
[ -f $R/etc/xiaoqiang_version ] && echo "XIAOMI_STOCK=1" || echo "XIAOMI_STOCK=0"
echo "RADIOS=$(uci show wireless 2>/dev/null | grep -c '=wifi-device$')"
echo "BOOTID=$(cat $R/proc/sys/kernel/random/boot_id 2>/dev/null)"
pidof sing-box >/dev/null 2>&1 && echo "SINGBOX=1" || echo "SINGBOX=0"
'''


@dataclass
class Profile:
    key: str
    title: str
    boards: tuple = ()
    status: str = "generic"        # verified | experimental | generic | unsupported
    note: str = ""
    refuse_reason: str = ""
    factory_partitions: tuple = ()
    require_factory_backup_on_flash: bool = False
    stock: dict = field(default_factory=dict)
    pins: dict = field(default_factory=dict)

    @property
    def supported(self) -> bool:
        return self.status != "unsupported"


def load_profiles() -> list:
    out = []
    for path in sorted((DATA / "devices").glob("*.json")):
        d = json.loads(path.read_text(encoding="utf-8"))
        out.append(Profile(
            key=d["key"], title=d["title"], boards=tuple(d.get("boards", ())),
            status=d.get("status", "experimental"), note=d.get("note", ""),
            refuse_reason=d.get("refuse_reason", ""),
            factory_partitions=tuple(d.get("factory_partitions", ())),
            require_factory_backup_on_flash=bool(d.get("require_factory_backup_on_flash")),
            stock=d.get("stock", {}), pins=d.get("pins", {})))
    return out


PROFILES = load_profiles()


def match_profile(board: str) -> Profile:
    """Known profile for the board, or a generic one built on the fly."""
    board = (board or "").strip().lower()
    for p in PROFILES:
        if board in p.boards:
            return p
    return Profile(key="generic", title=board or "unknown", boards=(board,), status="generic")


def device_state(info: dict) -> str:
    """stock - factory firmware; initramfs - OpenWrt in RAM (after XMiR); openwrt - installed;"""
    if info.get("OPENWRT") != "1":
        return "stock" if info.get("XIAOMI_STOCK") == "1" or info.get("BOARD", "") == "" else "unknown"
    if info.get("ROOTFS") in ("rootfs", "tmpfs", "ramfs"):
        return "initramfs"
    return "openwrt"


def read_info(tr) -> dict:
    code, out = tr.run(DETECT_SCRIPT, timeout=30)
    info = parse_kv(out)
    info["STATE"] = device_state(info)
    return info


def check_capabilities(info: dict, need_backend_space: bool = True):
    """Returns a list of warnings; raises StageError when the router can't run the VPN stack."""
    warns = []
    rel = info.get("RELEASE", "")
    if version_tuple(rel)[:2] < MIN_OPENWRT:
        raise StageError(t("err.old_openwrt", rel=rel or "?"))
    if info.get("PKGMGR") not in ("apk", "opkg"):
        raise StageError(t("err.no_pkgmgr"))
    mem = int(info.get("MEM_KB") or 0)
    if mem:
        if mem < RAM_HARD_KB:
            raise StageError(t("err.low_ram", have=mem // 1024, need=RAM_HARD_KB // 1024))
        if mem < RAM_REC_KB:
            warns.append(t("warn.ram", have=mem // 1024, rec=256))
    free = int(info.get("FREE_KB") or 0)
    if need_backend_space and free:
        if free < FLASH_HARD_KB:
            raise StageError(t("err.low_flash", have=free // 1024, need=FLASH_HARD_KB // 1024))
        if free < FLASH_REC_KB:
            warns.append(t("warn.flash", have=free // 1024, rec=FLASH_REC_KB // 1024))
    return warns


def board_id_ok(board: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9_.+-]+,[a-z0-9_.+-]+", (board or "").lower()))
