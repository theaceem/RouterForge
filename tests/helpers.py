import io
import json
import tempfile

from routerforge import links
from routerforge.emulator import FakeRouter
from routerforge.flasher import FlashTimings
from routerforge.i18n import set_language
from routerforge.scenario import Hooks, Job, JobParams, Waits
from routerforge.settings import Settings

SERVER_IP = "203.0.113.50"
BASE_IP = "198.51.100.7"
LINK = f"vless://11111111-2222-3333-4444-555555555555@{SERVER_IP}:443?type=tcp&security=reality&sni=example.com#Node-A"
SUB_URL = "https://sub.example.com/token123"


def fast_waits():
    return Waits(lan=10, reconnect=3, install=60, apply=3, exit_retries=2, exit_pause=0.05,
                 flash=FlashTimings(wait=20, pause=0.3, poll=0.2))


def make_env(**router_kw):
    set_language("en")
    router = FakeRouter(**router_kw)
    settings = Settings(data_dir=tempfile.mkdtemp(prefix="rf-data-"), backend="forkop")
    return router, settings


def make_job(router, settings, params=None, **kw):
    params = params or JobParams(source=LINK, ssid="HomeNet", wifi_password="supersecret1", client="Ivan")
    hooks = Hooks(pc_exit_ip=lambda: SERVER_IP if router.vpn_running() else BASE_IP, on_log=lambda s: None)
    return Job(settings, params, router.factory, hooks, waits=fast_waits(), **kw)


class FakeResp(io.BytesIO):
    def __init__(self, data, headers=None):
        super().__init__(data)
        self.headers = headers or {"Content-Length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def fake_opener(files: dict):
    """files: url-suffix -> bytes|dict. Used for the OpenWrt catalog and downloads."""
    def opener(url):
        for suffix, body in files.items():
            if url.endswith(suffix):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                return FakeResp(data)
        raise OSError(f"404 {url}")
    return opener


def open_session(router, settings, password="", **kw):
    from routerforge.maintenance import Session
    sess = Session(settings, router.factory, passwords=[password], log=lambda m: None, **kw)
    sess.apply_wait = 3
    return sess.open()
