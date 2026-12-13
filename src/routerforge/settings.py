"""User settings: language, country (Wi-Fi regdomain), timezone, backend, paths."""
from __future__ import annotations

import ipaddress
import json
import locale
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"


def _load_json(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def timezones() -> dict:
    """IANA zone name -> POSIX TZ string (what OpenWrt wants in system.timezone)."""
    return _load_json("timezones.json")


def countries() -> dict:
    """ISO country code -> {name, tz, lang, preset}."""
    return _load_json("countries.json")


def config_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "RouterForge"


def guess_language() -> str:
    try:
        loc = (locale.getlocale()[0] or os.environ.get("LANG", "")).lower()
    except Exception:
        loc = ""
    return "ru" if loc.startswith(("ru", "russian")) else "en"


@dataclass
class Settings:
    language: str = "auto"            # auto | ru | en
    theme: str = "auto"               # auto | dark | light
    country: str = "RU"               # Wi-Fi regulatory domain (ISO 3166-1 alpha-2)
    timezone: str = "Europe/Moscow"   # IANA name, must be a key of timezones.json
    exclusion_preset: str = "ru"      # name of a *.txt preset ("" = no exclusions)
    backend: str = "forkop"           # forkop | podkop
    lan_ip: str = "192.168.50.1"
    lan_prefix: int = 24
    install_ref: str = "main"         # git ref of the backend installer (pin a tag for reproducibility)
    subscription_update_interval: str = "1h"  # Forkop native subscription refresh interval
    dashboard_refresh_interval: str = "off"  # automatic router status refresh: off, 15s, 30s, 1m, 5m
    openwrt_version: str = ""         # "" = latest stable from downloads.openwrt.org
    encrypt_secrets: bool = False
    random_root_password: bool = True
    extra_direct: list = field(default_factory=list)  # domains that always bypass the VPN
    brand_name: str = ""              # shown on the client handout
    brand_contact: str = ""
    data_dir: str = ""

    # ---- derived -------------------------------------------------
    @property
    def lan_network(self) -> ipaddress.IPv4Network:
        return ipaddress.ip_network(f"{self.lan_ip}/{self.lan_prefix}", strict=False)

    @property
    def lan_net(self) -> str:
        return str(self.lan_network)

    @property
    def lan_mask(self) -> str:
        return str(self.lan_network.netmask)

    @property
    def tz_posix(self) -> str:
        return timezones().get(self.timezone, "UTC0")

    @property
    def lang(self) -> str:
        return guess_language() if self.language == "auto" else self.language

    @property
    def root(self) -> Path:
        return Path(self.data_dir) if self.data_dir else Path.home() / "RouterForge"

    def validate(self) -> list:
        errs = []
        if self.country not in countries():
            errs.append(f"unknown country code: {self.country}")
        if self.timezone not in timezones():
            errs.append(f"unknown timezone: {self.timezone}")
        if self.backend not in ("forkop", "podkop"):
            errs.append(f"unknown backend: {self.backend}")
        if self.subscription_update_interval not in ("15m", "30m", "1h", "3h", "6h", "12h", "24h"):
            errs.append("invalid subscription update interval")
        if self.dashboard_refresh_interval not in ("off", "15s", "30s", "1m", "5m"):
            errs.append("invalid dashboard refresh interval")
        try:
            ipaddress.ip_interface(f"{self.lan_ip}/{self.lan_prefix}")
        except ValueError:
            errs.append("invalid LAN address")
        return errs

    # ---- persistence ---------------------------------------------
    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Settings":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (data or {}).items() if k in known})

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        path = Path(path) if path else config_dir() / "settings.json"
        try:
            return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return cls()

    def save(self, path: Path | None = None) -> Path:
        path = Path(path) if path else config_dir() / "settings.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def apply_country(self, code: str) -> None:
        """Picking a country also picks its sensible defaults (timezone, preset)."""
        info = countries().get(code)
        if not info:
            raise ValueError(f"unknown country {code}")
        self.country, self.timezone = code, info["tz"]
        self.exclusion_preset = info.get("preset", "")
