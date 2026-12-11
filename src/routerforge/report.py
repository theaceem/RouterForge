"""Report, secrets, journal and client handout for a finished job."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from . import __version__
from .secrets_store import save_secrets
from .util import fmt_time, now, private_write, slugify, stamp_for_name

JOURNAL_FIELDS = ["date", "client", "ssid", "board", "model", "mac", "openwrt", "backend", "backend_version",
                  "status", "seconds", "folder"]


def append_journal(root: Path, row: dict) -> Path:
    path = Path(root) / "journal.csv"
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=JOURNAL_FIELDS)
        if new:
            w.writeheader()
        w.writerow({k: row.get(k, "") for k in JOURNAL_FIELDS})
    return path


def write_job_report(job, status: str = "ok") -> Path:
    s = job.s
    name = f"{stamp_for_name(job.started)}_{slugify(job.p.client or job.p.ssid)}"
    d = Path(s.root) / "clients" / name
    d.mkdir(parents=True, exist_ok=True)
    info = job.info
    report = {
        "routerforge": __version__,
        "started": job.started.isoformat(timespec="seconds"),
        "finished": now().isoformat(timespec="seconds"),
        "client": job.p.client, "ssid": job.p.ssid,
        "router": {k: info.get(k, "") for k in ("BOARD", "MODEL", "RELEASE", "TARGET", "ARCH", "MAC", "MEM_KB", "FREE_KB")},
        "profile": {"key": getattr(job.profile, "key", ""), "status": getattr(job.profile, "status", "")},
        "backend": {"name": job.backend.name if job.backend else "", "template_verified": getattr(job.backend, "verified", None)},
        "settings": {"country": s.country, "timezone": s.timezone, "lan": s.lan_net, "preset": s.exclusion_preset,
                     "exclusions": len(job.exclusions), "vpn_mode": getattr(job, "spec_kind", "")},
        "firmware_installed": job.firmware_installed,
        "snapshots": {"before": job.snap_before.name if job.snap_before else "", "after": job.snap_after.name if job.snap_after else ""},
        "stages": job.stage_log, "checks": job.checks, "warnings": job.warnings,
    }
    private_write(d / "report.json", json.dumps(report, ensure_ascii=False, indent=2))
    lines = [f"RouterForge {__version__}  ·  {job.started:%Y-%m-%d %H:%M} ({job.started:%z})", "",
             f"Client: {job.p.client or '-'}   Router: {info.get('MODEL') or info.get('BOARD')}   OpenWrt {info.get('RELEASE')}",
             f"Backend: {report['backend']['name']}   Country: {s.country}   TZ: {s.timezone}", "", "Stages:"]
    lines += [f"  {x['title']:<32}{x['seconds']:>7}s  {x['detail']}" for x in job.stage_log]
    lines += ["", "Checks:"] + [f"  [{'OK' if c['ok'] else ('FAIL' if c['hard'] else 'n/a')}] {c['name']}" for c in job.checks]
    if job.warnings:
        lines += ["", "Warnings:"] + [f"  - {w}" for w in job.warnings]
    lines += ["", "Secrets are NOT in this file."]
    private_write(d / "report.txt", "\n".join(lines) + "\n")

    secrets = {"client": job.p.client, "router_ip": job.host, "ssid": job.p.ssid, "wifi_password": job.p.wifi_password,
               "root_password": job.secrets.get("root_password", ""), "vpn": job.p.source}
    save_secrets(d, secrets, job.p.secrets_passphrase if s.encrypt_secrets else "")
    try:
        from .handout import make_handout
        make_handout(d / "handout.pdf", job.p.ssid, job.p.wifi_password, s.lang, s.brand_name, s.brand_contact)
    except Exception as exc:  # reportlab/font missing: not fatal
        job.log(f"   · handout PDF skipped ({exc})")
    s.root.mkdir(parents=True, exist_ok=True)
    append_journal(s.root, {"date": job.started.strftime("%Y-%m-%d %H:%M"), "client": job.p.client, "ssid": job.p.ssid,
                            "board": info.get("BOARD", ""), "model": info.get("MODEL", ""), "mac": info.get("MAC", ""),
                            "openwrt": info.get("RELEASE", ""), "backend": report["backend"]["name"], "backend_version": "",
                            "status": status, "seconds": round(sum(x["seconds"] for x in job.stage_log)), "folder": str(d)})
    return d
