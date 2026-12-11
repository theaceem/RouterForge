"""OpenWrt image catalog (same data the official Firmware Selector uses), download and verification.

Sources on downloads.openwrt.org:
  /.versions.json                          -> stable version + list
  /releases/<v>/.overview.json             -> model catalog (id, titles, target)
  /releases/<v>/targets/<t>/profiles.json  -> image names + SHA-256 for every model of a target
Images are verified by SHA-256: a hash pinned in the device profile wins, otherwise the hash
published in profiles.json (or the target's sha256sums) is used. No hash -> no flashing."""
from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .errors import StageError
from .i18n import t
from .util import sha256_file, version_tuple

BASE = "https://downloads.openwrt.org"


@dataclass
class ImageRef:
    name: str
    url: str
    sha256: str
    type: str = ""
    filesystem: str = ""
    pinned: bool = False


@dataclass
class ModelEntry:
    id: str
    title: str
    target: str


class Catalog:
    def __init__(self, base: str = BASE, opener=None):
        self.base = base.rstrip("/")
        self._open = opener or (lambda url: urllib.request.urlopen(url, timeout=60))
        self._cache: dict = {}

    # ---- low level ------------------------------------------------
    def _read(self, path: str) -> bytes:
        with self._open(f"{self.base}/{path.lstrip('/')}") as resp:
            return resp.read()

    def _json(self, path: str):
        if path not in self._cache:
            try:
                self._cache[path] = json.loads(self._read(path).decode("utf-8"))
            except Exception as exc:
                raise StageError(f"OpenWrt catalog unavailable ({path})", f"{exc}. The PC needs internet access to downloads.openwrt.org.")
        return self._cache[path]

    # ---- catalog --------------------------------------------------
    def versions(self) -> dict:
        d = self._json(".versions.json")
        return {"stable": d.get("stable_version", ""), "list": d.get("versions_list", [])}

    def default_version(self, requested: str = "") -> str:
        v = requested or self.versions()["stable"]
        if not v or v.upper() == "SNAPSHOT":
            raise StageError("Snapshots are not supported - pick a release")
        return v

    def models(self, version: str) -> list:
        data = self._json(f"releases/{version}/.overview.json")
        out = []
        for p in data.get("profiles", []):
            titles = p.get("titles") or []
            title = titles[0].get("title") or " ".join(x for x in (titles[0].get("vendor"), titles[0].get("model"), titles[0].get("variant")) if x) if titles else p["id"]
            out.append(ModelEntry(p["id"], title, p.get("target", "")))
        return out

    def search(self, version: str, query: str, limit: int = 20) -> list:
        q = query.lower().strip()
        hits = [m for m in self.models(version) if q in m.title.lower() or q in m.id.lower()]
        return hits[:limit]

    def profiles(self, version: str, target: str) -> dict:
        return self._json(f"releases/{version}/targets/{target}/profiles.json")

    @staticmethod
    def _match_profile(profiles: dict, board: str):
        """Board name from the router ('xiaomi,mi-router-ax3000t') -> entry of profiles.json."""
        b = board.lower()
        for key, entry in profiles.items():
            if key.lower() == b or key.lower().replace("_", ",", 1) == b:
                return key, entry
            if b in [s.lower() for s in entry.get("supported_devices", [])]:
                return key, entry
        return None, None

    def find_target(self, version: str, board: str, hint_target: str = "") -> str:
        """Which target (e.g. mediatek/filogic) holds this board. The router's own target is tried first."""
        if hint_target:
            try:
                if self._match_profile(self.profiles(version, hint_target).get("profiles", {}), board)[0]:
                    return hint_target
            except StageError:
                pass
        for m in self.models(version):
            key = m.id.lower()
            if key == board.lower() or key.replace("_", ",", 1) == board.lower():
                return m.target
        raise StageError(t("fw.no_image", board=board, ver=version))

    def find_image(self, version: str, board: str, kind: str = "sysupgrade", hint_target: str = "",
                   name_match: str = "", pins: dict | None = None) -> ImageRef:
        target = self.find_target(version, board, hint_target)
        data = self.profiles(version, target)
        key, entry = self._match_profile(data.get("profiles", {}), board)
        if not entry:
            raise StageError(t("fw.no_image", board=board, ver=version))
        images = entry.get("images", [])
        if name_match:
            cands = [i for i in images if re.search(name_match, i.get("name", ""))]
        else:
            cands = [i for i in images if i.get("type") == kind]
            cands.sort(key=lambda i: i.get("filesystem") != "squashfs")  # squashfs first
        if not cands:
            raise StageError(t("fw.no_image", board=board, ver=version))
        img = cands[0]
        name = img["name"]
        pin = (pins or {}).get(version, {}).get(name)
        sha = pin or img.get("sha256") or self._sha_from_sums(version, target, name)
        if not sha:
            raise StageError(f"No published SHA-256 for {name} - refusing to use an unverifiable image")
        return ImageRef(name=name, url=f"{self.base}/releases/{version}/targets/{target}/{name}",
                        sha256=sha.lower(), type=img.get("type", ""), filesystem=img.get("filesystem", ""),
                        pinned=bool(pin))

    def _sha_from_sums(self, version: str, target: str, name: str) -> str:
        try:
            text = self._read(f"releases/{version}/targets/{target}/sha256sums").decode()
        except Exception:
            return ""
        for line in text.splitlines():
            m = re.match(r"([0-9a-f]{64})\s+\*?(.+)$", line.strip())
            if m and m.group(2) == name:
                return m.group(1)
        return ""

    # ---- download -------------------------------------------------
    def fetch(self, image: ImageRef, dest_dir, log=lambda s: None) -> Path:
        dest = Path(dest_dir)
        dest.mkdir(parents=True, exist_ok=True)
        path = dest / image.name
        if path.exists() and sha256_file(path) == image.sha256:
            log("   " + t("fw.cached", name=path.name) + " ✓")
            return path
        tmp = dest / (image.name + ".part")
        h = hashlib.sha256()
        try:
            with self._open(image.url) as resp, open(tmp, "wb") as fh:
                total = int(getattr(resp, "headers", {}).get("Content-Length") or 0) if hasattr(resp, "headers") else 0
                got, mark = 0, 0.25
                while True:
                    chunk = resp.read(1 << 18)
                    if not chunk:
                        break
                    fh.write(chunk)
                    h.update(chunk)
                    got += len(chunk)
                    if total and got / total >= mark:
                        log(f"   {int(got * 100 / total)}%")
                        mark += 0.25
        except Exception as exc:
            tmp.unlink(missing_ok=True)
            raise StageError(f"Could not download {image.name}", f"{exc}. The PC needs internet access to downloads.openwrt.org, "
                             "or provide your own image file.")
        if h.hexdigest() != image.sha256:
            tmp.unlink(missing_ok=True)
            raise StageError(t("fw.bad_hash"), f"got {h.hexdigest()[:16]}…, expected {image.sha256[:16]}…")
        tmp.replace(path)
        log("   " + t("fw.verified", name=image.name) + " ✓" + (" (pinned)" if image.pinned else ""))
        return path
