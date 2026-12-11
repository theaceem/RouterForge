from __future__ import annotations

from ..settings import Settings
from .base import Backend, Check, VpnSpec
from .forkop import ForkopBackend
from .podkop import PodkopBackend

BACKENDS = {"forkop": ForkopBackend, "podkop": PodkopBackend}


def get_backend(name: str, settings: Settings | None = None) -> Backend:
    try:
        return BACKENDS[name](settings)
    except KeyError:
        raise ValueError(f"unknown backend '{name}'")


def detect_installed(info: dict, settings: Settings | None = None):
    """Backend that is already on the router (Forkop wins when both are present), or None."""
    if info.get("FORKOP") == "1":
        return get_backend("forkop", settings)
    if info.get("PODKOP") == "1":
        return get_backend("podkop", settings)
    return None
