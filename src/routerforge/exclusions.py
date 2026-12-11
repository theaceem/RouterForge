"""Exclusion lists (domains that bypass the VPN): presets, parsing, validation."""
from __future__ import annotations

import re
from pathlib import Path

from .settings import DATA, Settings

DOMAIN_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?\.)+[a-z0-9-]{2,63}$")
IP_RE = re.compile(r"^(\d{1,3}\.){3}\d{1,3}(/\d{1,2})?$|^[0-9a-f:]+(/\d{1,3})?$", re.I)


def parse_domains(text: str):
    """Returns (domains, problems). Comments start with # or //; duplicates are dropped."""
    domains, problems, seen = [], [], set()
    for n, line in enumerate(text.splitlines(), 1):
        raw = line.split("#")[0]
        if raw.strip().startswith("//"):
            continue
        raw = re.split(r"\s+//", raw)[0].strip().lower()  # "domain // comment", but keep "https://"
        if not raw:
            continue
        raw = re.sub(r"^https?://", "", raw).split("/")[0]
        if IP_RE.match(raw):
            problems.append(f"line {n}: '{raw}' is an IP, not a domain (skipped)")
            continue
        if not DOMAIN_RE.match(raw):
            problems.append(f"line {n}: '{raw}' is not a valid domain (skipped)")
            continue
        if raw not in seen:
            seen.add(raw)
            domains.append(raw)
    return domains, problems


def preset_dirs(settings: Settings | None = None):
    dirs = [DATA / "exclusions"]
    if settings:
        dirs.append(settings.root / "exclusions")  # user presets live next to the data
    return dirs


def list_presets(settings: Settings | None = None) -> list:
    names = set()
    for d in preset_dirs(settings):
        if d.is_dir():
            names.update(p.stem for p in d.glob("*.txt"))
    return sorted(names)


def load_preset(name: str, settings: Settings | None = None) -> list:
    if not name:
        return []
    for d in reversed(preset_dirs(settings)):  # user presets win over built-in ones
        p = d / f"{name}.txt"
        if p.is_file():
            domains, _ = parse_domains(p.read_text(encoding="utf-8"))
            return domains
    raise FileNotFoundError(f"exclusion preset '{name}' not found")


def build_list(settings: Settings, custom_text: str = "", server_host: str = "") -> list:
    """Final list: preset + user's own lines + always-direct domains + the VPN server's host
    (the tunnel to the server itself must never go through the tunnel)."""
    out = list(load_preset(settings.exclusion_preset, settings))
    extra, _ = parse_domains(custom_text) if custom_text else ([], [])
    extra += [d.strip().lower() for d in settings.extra_direct if d.strip()]
    if server_host and not IP_RE.match(server_host):
        extra.append(server_host.lower())
    for d in extra:
        if d and d not in out:
            out.append(d)
    return out
