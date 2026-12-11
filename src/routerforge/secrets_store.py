"""Client secrets (Wi-Fi password, root password, VPN link): plain file or passphrase-encrypted."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path

from .i18n import t
from .util import private_write

ORDER = ("client", "router_ip", "ssid", "wifi_password", "root_password", "vpn")


def _derive(passphrase: str, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return base64.urlsafe_b64encode(Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(passphrase.encode("utf-8")))


def save_secrets(directory, data: dict, passphrase: str = "") -> Path:
    directory = Path(directory)
    if passphrase:
        try:
            from cryptography.fernet import Fernet
        except ImportError as exc:
            raise RuntimeError("encryption needs the 'cryptography' package: pip install cryptography") from exc
        salt = os.urandom(16)
        token = Fernet(_derive(passphrase, salt)).encrypt(json.dumps(data, ensure_ascii=False).encode("utf-8"))
        blob = json.dumps({"v": 1, "kdf": "scrypt", "salt": base64.b64encode(salt).decode(), "data": token.decode()})
        path = directory / "secrets.enc"
        private_write(path, blob)
        return path
    keys = [k for k in ORDER if k in data] + [k for k in data if k not in ORDER]
    lines = [f"# {t('secrets.warn')}", ""] + [f"{k}: {data[k]}" for k in keys]
    path = directory / "secrets.txt"
    private_write(path, "\n".join(lines) + "\n")
    return path


def load_secrets(path, passphrase: str = "") -> dict:
    path = Path(path)
    if path.suffix == ".enc":
        from cryptography.fernet import Fernet, InvalidToken
        blob = json.loads(path.read_text(encoding="utf-8"))
        try:
            raw = Fernet(_derive(passphrase, base64.b64decode(blob["salt"]))).decrypt(blob["data"].encode())
        except InvalidToken:
            raise ValueError("wrong passphrase or damaged file")
        return json.loads(raw.decode("utf-8"))
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and ": " in line:
            k, v = line.split(": ", 1)
            out[k] = v
    return out
