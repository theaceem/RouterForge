"""Flashing OpenWrt onto a router that already runs OpenWrt (sysupgrade over SSH)."""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass

from .devices import DETECT_SCRIPT, PRELUDE, device_state
from .errors import AuthError, Cancelled, StageError, TransportError
from .i18n import t
from .util import parse_kv, sha256_bytes

MIN_IMAGE_BYTES = 4 * 1024 * 1024


@dataclass
class FlashTimings:
    wait: float = 420      # how long to wait for the router to come back
    pause: float = 8       # initial pause (let it start rebooting)
    poll: float = 3


def flash_sysupgrade(tr, factory, host, image_bytes: bytes, log=lambda s: None,
                     check_cancel=lambda: None, timings: FlashTimings | None = None):
    """Upload, verify on the router, `sysupgrade -T`, `sysupgrade -n`, wait for the new system.
    Returns (new_transport, info). Cancelling is safe until sysupgrade -n is started."""
    timings = timings or FlashTimings()
    if len(image_bytes) < MIN_IMAGE_BYTES:
        raise StageError("The image is too small to be a firmware", f"{len(image_bytes)} bytes")
    local_sha = sha256_bytes(image_bytes)
    log(f"   uploading {len(image_bytes) // 1024 // 1024} MB…")
    check_cancel()
    tr.put_file("/tmp/rf-fw.bin", image_bytes)
    code, out = tr.run(PRELUDE + 'echo "SHA=$(sha256sum "$R/tmp/rf-fw.bin" | cut -d" " -f1)"\n'
                       'echo "BOOTID=$(cat $R/proc/sys/kernel/random/boot_id 2>/dev/null)"\n', timeout=60)
    kv = parse_kv(out)
    if kv.get("SHA") != local_sha:
        raise StageError(t("fw.upload_mismatch"))
    old_boot = kv.get("BOOTID", "")
    code, out = tr.run(PRELUDE + 'sysupgrade -T "$R/tmp/rf-fw.bin" 2>&1; echo "TEST_EXIT=$?"\n', timeout=60)
    if "TEST_EXIT=0" not in out:
        raise StageError(t("fw.rejected"), out.strip()[-300:])
    check_cancel()
    log("   ⚠ starting sysupgrade - DO NOT power the router off")
    tr.run(PRELUDE + 'nohup sh -c \'sleep 2; sysupgrade -n "\'"$R"\'/tmp/rf-fw.bin"\' >/dev/null 2>&1 &\nexit 0\n', timeout=20)
    try:
        tr.close()
    except Exception:
        pass
    deadline = time.monotonic() + timings.wait
    time.sleep(timings.pause)
    last = ""
    while time.monotonic() < deadline:
        try:
            new = factory(host, [""])
        except AuthError:
            raise StageError("After flashing the router asks for a password - this is not a clean OpenWrt")
        except TransportError as exc:
            last = str(exc)
            time.sleep(timings.poll)
            continue
        try:
            code, out = new.run(DETECT_SCRIPT, timeout=30)
        except TransportError as exc:
            last = str(exc)
            new.close()
            time.sleep(timings.poll)
            continue
        info = parse_kv(out)
        if info.get("BOOTID") and info["BOOTID"] == old_boot:
            new.close()                    # still the old system - reboot has not begun
            time.sleep(timings.poll)
            continue
        info["STATE"] = device_state(info)
        if info["STATE"] != "openwrt":
            # early boot can look odd for a moment - keep polling, report the last state if it never settles
            last = f"state '{info['STATE']}' instead of permanent OpenWrt"
            new.close()
            time.sleep(timings.poll)
            continue
        return new, info
    raise StageError(t("fw.no_return"), "Wait 3-5 more minutes; a red LED means recovery mode (TFTP). " + last)
