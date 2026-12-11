"""Share links and subscriptions: extraction, parsing, server list for the picker."""
from __future__ import annotations

import base64
import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

SCHEMES = ("vless", "vmess", "trojan", "ss", "hysteria2", "hy2", "tuic")
LINK_RE = re.compile(r"(?:%s)://[^\s\"'<>]+" % "|".join(SCHEMES), re.I)


@dataclass
class Server:
    raw: str
    scheme: str
    host: str = ""
    port: int = 0
    name: str = ""
    transport: str = ""   # tcp / ws / grpc / xhttp ...
    security: str = ""    # reality / tls / none

    @property
    def label(self) -> str:
        extra = "/".join(x for x in (self.transport, self.security) if x)
        return f"{self.name or self.host}  ·  {self.scheme}{' ' + extra if extra else ''}  ·  {self.host}:{self.port}"


@dataclass
class Source:
    """What the user pasted: a single link or a subscription URL."""
    kind: str                       # "link" | "subscription"
    value: str                      # the link or the URL
    servers: list = field(default_factory=list)
    fetch_error: str = ""

    @property
    def host(self) -> str:
        """Host of the (first) server, used to keep it out of the VPN routing."""
        return self.servers[0].host if self.servers else ""


def _b64(text: str) -> str:
    s = re.sub(r"\s+", "", text)
    s += "=" * (-len(s) % 4)
    try:
        return base64.b64decode(s, altchars=b"-_" if ("-" in s or "_" in s) else None).decode("utf-8", "ignore")
    except Exception:
        return ""


def extract_links(text: str) -> list:
    found = LINK_RE.findall(text) or LINK_RE.findall(_b64(text))
    seen, out = set(), []
    for link in found:
        if link not in seen:
            seen.add(link)
            out.append(link)
    return out


def parse_link(raw: str) -> Server:
    scheme = raw.split("://", 1)[0].lower()
    srv = Server(raw=raw, scheme=scheme)
    try:
        if scheme == "vmess":
            data = json.loads(_b64(raw[8:]) or "{}")
            srv.host, srv.port = str(data.get("add", "")), int(data.get("port") or 0)
            srv.name, srv.transport = data.get("ps", ""), data.get("net", "tcp")
            srv.security = data.get("tls", "")
            return srv
        sp = urllib.parse.urlsplit(raw)
        if scheme == "ss" and "@" not in raw.split("#")[0]:  # legacy: ss://base64(method:pass@host:port)
            inner = _b64(raw[5:].split("#")[0])
            sp = urllib.parse.urlsplit("ss://" + inner)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(sp.query).items()}
        srv.host, srv.port = sp.hostname or "", sp.port or 0
        srv.name = urllib.parse.unquote(sp.fragment) or ""
        srv.transport = q.get("type", "tcp" if scheme in ("vless", "trojan") else "")
        srv.security = q.get("security", "")
    except (ValueError, json.JSONDecodeError):
        pass
    return srv


def sort_servers(servers: list) -> list:
    """Stable preference: Reality over TLS over others, TCP over exotic transports."""
    rank = lambda s: (s.security != "reality", s.transport not in ("tcp", ""), s.name)
    return sorted(servers, key=rank)


def fetch_subscription(url: str, opener=None) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "v2rayN/6.0"})
    opener = opener or (lambda r: urllib.request.urlopen(r, timeout=15))
    with opener(req) as resp:
        return resp.read().decode("utf-8", "ignore")


def resolve_source(text: str, opener=None) -> Source:
    """Interpret the 'subscription' field. A URL stays a subscription (the VPN backend
    consumes it natively); a pasted link is a single server. Raises ValueError on garbage."""
    text = (text or "").strip()
    if not text:
        raise ValueError("empty")
    if text.lower().startswith(("http://", "https://")):
        src = Source("subscription", text)
        try:
            src.servers = sort_servers([parse_link(x) for x in extract_links(fetch_subscription(text, opener))])
        except Exception as exc:  # panels that need HWID etc. - still usable, just no preview
            src.fetch_error = str(exc)
        return src
    links = extract_links(text)
    if not links:
        raise ValueError("no share links found")
    servers = sort_servers([parse_link(x) for x in links])
    bad = [s for s in servers if not (s.host and s.port)]
    if len(bad) == len(servers):
        raise ValueError("the link has no host/port")
    good = [s for s in servers if s.host and s.port]
    return Source("link", good[0].raw, good)
