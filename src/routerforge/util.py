"""Small helpers: shell quoting, key=value parsing, hashing, time."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime
from pathlib import Path


def sh_quote(value) -> str:
    """Safe single-quote escaping for POSIX sh."""
    return "'" + str(value).replace("'", "'\\''") + "'"


def parse_kv(out: str) -> dict:
    """Parse `KEY=value` lines emitted by our router-side scripts."""
    d = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            if re.fullmatch(r"[A-Z0-9_]+", k):
                d[k] = v.strip()
    return d


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def now() -> datetime:
    """Local time of the PC, timezone-aware."""
    return datetime.now().astimezone()


def stamp_for_name(dt: datetime | None = None) -> str:
    return (dt or now()).strftime("%Y-%m-%d_%H-%M-%S")


def fmt_time(dt: datetime) -> str:
    return dt.strftime("%H:%M:%S")


def fmt_dur(sec: float) -> str:
    sec = int(round(sec))
    m, s = divmod(sec, 60)
    return f"{m}:{s:02d}"


def slugify(text: str, default: str = "client", limit: int = 40) -> str:
    slug = re.sub(r"[^\w.-]+", "_", text or "", flags=re.U).strip("_")[:limit]
    return slug or default


def private_write(path: Path, data: bytes | str) -> None:
    """Write a file readable only by the owner (best effort on Windows)."""
    path = Path(path)
    if isinstance(data, str):
        data = data.encode("utf-8")
    path.write_bytes(data)
    try:
        path.chmod(0o600)
    except OSError:
        pass


def version_tuple(text: str) -> tuple:
    """'25.12.6' -> (25, 12, 6); 'SNAPSHOT' -> (999,)."""
    if not text:
        return (0,)
    if text.upper().startswith("SNAPSHOT"):
        return (999,)
    nums = re.findall(r"\d+", text.split("-")[0])
    return tuple(int(n) for n in nums[:3]) or (0,)
