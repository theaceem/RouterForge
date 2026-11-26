"""RouterForge — ядро: проверка вводных, определение модели, бэкапы, настройка роутера по SSH.

Ядро не знает ни про GUI, ни про paramiko: ему нужен только «транспорт» с методом
run(script, timeout, on_line) -> (код, вывод). Поэтому его можно целиком прогнать на эмуляторе роутера.
"""

import base64
import csv
import hashlib
import io
import json
import re
import secrets
import socket
import string
import tarfile
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from rf_transport import AuthError, TransportError

VERSION = "1.1"
MSK = timezone(timedelta(hours=3))  # в России нет перехода на летнее время; tzdata на Windows не нужен

LAN_IP = "192.168.50.1"
LAN_NET = "192.168.50.0/24"
LAN_MASK = "255.255.255.0"
DEFAULT_HOSTS = ("192.168.1.1", LAN_IP)
PODKOP_INSTALL_URL = "https://raw.githubusercontent.com/itdoginfo/podkop/refs/heads/main/install.sh"
MIN_FREE_KB = 15360
HERE = Path(__file__).resolve().parent


# ───────────────────────── время ─────────────────────────

def now():
    return datetime.now(MSK)


def stamp_for_name(dt=None):
    return (dt or now()).strftime("%Y-%m-%d_%H-%M-%S")


def fmt_time(dt):
    return dt.strftime("%H:%M:%S")


def fmt_dur(sec):
    sec = int(round(sec))
    m, s = divmod(sec, 60)
    return f"{m}:{s:02d}"


# ───────────────────────── ссылки и валидация ─────────────────────────

VLESS_RE = re.compile(r"vless://[^\s\"'<>]+")


def sh_quote(value):
    """Безопасное одинарное квотирование для sh."""
    return "'" + str(value).replace("'", "'\\''") + "'"


def _b64_decode(text):
    s = re.sub(r"\s+", "", text)
    s += "=" * (-len(s) % 4)
    try:
        alt = b"-_" if ("-" in s or "_" in s) else None
        return base64.b64decode(s, altchars=alt).decode("utf-8", "ignore")
    except Exception:
        return ""


def extract_links(text):
    links = VLESS_RE.findall(text) or VLESS_RE.findall(_b64_decode(text))
    seen, out = set(), []
    for link in links:
        if link not in seen:
            seen.add(link)
            out.append(link)
    return out


def fetch_subscription(url):
    req = urllib.request.Request(url, headers={"User-Agent": "v2rayN/6.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode("utf-8", "ignore")


def parse_vless(link):
    sp = urllib.parse.urlsplit(link)
    q = {k: v[0] for k, v in urllib.parse.parse_qs(sp.query).items()}
    return {
        "link": link,
        "host": sp.hostname or "",
        "port": sp.port or 0,
        "uuid": urllib.parse.unquote(sp.username or ""),
        "name": urllib.parse.unquote(sp.fragment) or "без имени",
        "type": q.get("type", "tcp"),
        "security": q.get("security", ""),
        "params": q,
    }


UNSUPPORTED_TRANSPORTS = ("xhttp", "splithttp")


def choose_link(links):
    """Из набора ссылок выбирает ту, что потянет sing-box в Podkop. Предпочтение: Reality + TCP."""
    parsed = [parse_vless(x) for x in links]
    ok = []
    for p in parsed:
        if not (p["host"] and p["port"] and p["uuid"]):
            continue
        if p["type"] in UNSUPPORTED_TRANSPORTS:
            continue
        ok.append(p)
    if not ok:
        if parsed and all(p["type"] in UNSUPPORTED_TRANSPORTS for p in parsed):
            raise ValueError("Все ссылки с транспортом xHTTP — Podkop (sing-box) его не поддерживает. "
                             "Возьмите в панели ссылку TCP Reality.")
        raise ValueError("Не нашёл рабочую vless:// ссылку (нужны uuid@хост:порт).")
    ok.sort(key=lambda p: (p["security"] != "reality", p["type"] != "tcp"))
    return ok[0]


def resolve_subscription(text):
    """Что вставили в поле «Подписка»: vless:// или URL подписки. Возвращает выбранную ссылку (dict)."""
    text = (text or "").strip()
    if not text:
        raise ValueError("Поле «Подписка» пустое: вставьте ссылку vless:// или URL подписки.")
    if text.lower().startswith(("http://", "https://")):
        try:
            body = fetch_subscription(text)
        except Exception as exc:
            raise ValueError(f"Подписка не открылась: {exc}")
        links = extract_links(body)
        if not links:
            raise ValueError("В подписке нет vless:// ссылок (панель может требовать HWID или отдаёт другой формат). "
                             "Вставьте саму ссылку vless://.")
    else:
        links = extract_links(text)
        if not links:
            raise ValueError("Не нашёл vless:// в поле «Подписка».")
    return choose_link(links)


def validate_wifi(ssid, key):
    errs = []
    if not ssid:
        errs.append("Название сети пустое.")
    elif len(ssid.encode("utf-8")) > 32:
        errs.append("Название сети длиннее 32 байт.")
    elif any(ord(c) < 32 for c in ssid):
        errs.append("В названии сети есть управляющие символы.")
    if not key:
        errs.append("Пароль сети пустой.")
    elif re.fullmatch(r"[0-9a-fA-F]{64}", key):
        pass
    elif not (8 <= len(key) <= 63) or any(not (32 <= ord(c) < 127) for c in key):
        errs.append("Пароль Wi-Fi: 8–63 символа, только латиница/цифры/знаки (без русских букв).")
    return errs


def gen_password(n=14):
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(n))


def load_exclusions(extra_hosts=()):
    domains = []
    path = HERE / "exclusions_ru.txt"
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("//")[0].split("#")[0].strip().lower()
        if line and line not in domains:
            domains.append(line)
    for d in ("h1cloud.net", *extra_hosts):
        d = d.strip().lower()
        if d and not re.fullmatch(r"[0-9.]+|[0-9a-f:]+", d) and d not in domains:
            domains.append(d)
    return domains



# ───────────────────────── образы OpenWrt ─────────────────────────

FW_VERSION = "25.12.6"
FW_BASE = f"https://downloads.openwrt.org/releases/{FW_VERSION}/targets/mediatek/filogic/"
FW_SYSUPGRADE = f"openwrt-{FW_VERSION}-mediatek-filogic-xiaomi_mi-router-ax3000t-squashfs-sysupgrade.bin"
FW_INITRAMFS = f"openwrt-{FW_VERSION}-mediatek-filogic-xiaomi_mi-router-ax3000t-initramfs-factory.ubi"
# контрольные суммы с downloads.openwrt.org/releases/25.12.6/.../sha256sums (не ubootmod!)
FW_SHA256 = {
    FW_SYSUPGRADE: "286dbbaf16588c22daeaf6dbc8ca02573a1c30fbeb8592e3ba58b865c8726043",
    FW_INITRAMFS: "4ec4eb9d5d9e03cf437c0942d9389343e3b70536fbe3a84827db04fcb8482c2f",
}


def _file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_firmware(dest_dir, name=FW_SYSUPGRADE, log=lambda s: None, urlopen=None):
    """Скачивает официальный образ в dest_dir и сверяет SHA-256 с зашитой в программу.
    Уже скачанный и совпавший файл берётся из кэша. Возвращает Path."""
    want = FW_SHA256[name]
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / name
    if path.exists() and _file_sha256(path) == want:
        log(f"   образ из кэша: {path.name} ✓")
        return path
    urlopen = urlopen or (lambda u: urllib.request.urlopen(u, timeout=60))
    tmp = dest / (name + ".part")
    try:
        with urlopen(FW_BASE + name) as resp, open(tmp, "wb") as fh:
            total = int(resp.headers.get("Content-Length") or 0)
            got, next_mark = 0, 0.25
            h = hashlib.sha256()
            while True:
                chunk = resp.read(1 << 18)
                if not chunk:
                    break
                fh.write(chunk)
                h.update(chunk)
                got += len(chunk)
                if total and got / total >= next_mark:
                    log(f"   скачано {int(got * 100 / total)}%")
                    next_mark += 0.25
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        raise StageError(f"Не скачался образ {name}", f"{exc}. Нужен интернет на ПК (downloads.openwrt.org) "
                         f"или укажите свой файл в «Дополнительно».")
    if h.hexdigest() != want:
        tmp.unlink(missing_ok=True)
        raise StageError("Контрольная сумма образа не совпала — файл удалён, роутер не тронут",
                         f"получено {h.hexdigest()[:16]}…, ожидалось {want[:16]}…")
    tmp.replace(path)
    log(f"   образ скачан и сверен по SHA-256: {name} ✓")
    return path

# ───────────────────────── профили моделей ─────────────────────────

@dataclass
class Profile:
    key: str
    title: str
    boards: tuple
    note: str = ""
    supported: bool = True
    refuse_reason: str = ""


PROFILES = [
    Profile(
        key="ax3000t",
        title="Xiaomi AX3000T (OpenWrt 25.12)",
        boards=("xiaomi,mi-router-ax3000t",),
        note="MT7981, два радио, свитч AN8855 (диоды портов не горят — это норма).",
    ),
    Profile(
        key="ax3000t-ubootmod",
        title="Xiaomi AX3000T (ubootmod)",
        boards=("xiaomi,mi-router-ax3000t-ubootmod",),
        supported=False,
        refuse_reason="Образ ubootmod — другая раскладка памяти; для продаваемых роутеров он не проверен.",
    ),
]
AUTO_KEY = "auto"
AUTO_TITLE = "Определить автоматически"


def profile_titles():
    return [AUTO_TITLE] + [p.title for p in PROFILES if p.supported]


def profile_by_title(title):
    for p in PROFILES:
        if p.title == title:
            return p
    return None


def match_profile(board, model=""):
    board = (board or "").strip().lower()
    for p in PROFILES:
        if board in p.boards:
            return p
    return None


# ───────────────────────── ошибки/параметры ─────────────────────────

class StageError(Exception):
    def __init__(self, msg, hint=""):
        super().__init__(msg)
        self.msg = msg
        self.hint = hint


class Cancelled(Exception):
    pass


@dataclass
class JobParams:
    subscription: str
    model_title: str          # AUTO_TITLE или заголовок профиля
    password: str             # текущий root-пароль роутера ("" у свежего OpenWrt)
    ssid: str
    wifi_key: str
    host: str = ""            # пусто = пробуем 192.168.1.1 и 192.168.50.1
    firmware_path: str = ""   # свой sysupgrade-образ; пусто = скачать и проверить официальный
    set_root_password: bool = True
    out_root: Path = field(default_factory=lambda: Path.home() / "RouterForge")


STAGES = [
    ("connect", "Подключение к роутеру"),
    ("detect", "Определение модели"),
    ("firmware", "Прошивка OpenWrt"),
    ("backup_before", "Резервная копия — до"),
    ("lan", "Подсеть 192.168.50.x"),
    ("time", "Время и пояс МСК"),
    ("net", "Интернет на роутере"),
    ("podkop", "Установка Podkop"),
    ("vpn", "Настройка VPN"),
    ("wifi", "Wi-Fi"),
    ("system", "Пароль роутера"),
    ("apply", "Применение"),
    ("verify", "Проверка"),
    ("backup_after", "Резервная копия — после"),
    ("report", "Отчёт"),
]


# ───────────────────────── скрипты для роутера ─────────────────────────
# Все пути идут через $R: на реальном роутере он пустой, в эмуляторе указывает на песочницу.

PRELUDE = 'R="${RF_ROOT:-}"\n'


def device_state(info):
    """stock — заводская Xiaomi; initramfs — OpenWrt во временной памяти (после XMiR); openwrt — установлена."""
    if info.get("OPENWRT") != "1":
        return "stock" if info.get("XIAOMI_STOCK") == "1" or info.get("BOARD") == "" else "unknown"
    if info.get("ROOTFS") in ("rootfs", "tmpfs", "ramfs"):
        return "initramfs"
    return "openwrt"


def _kv(out):
    d = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            if re.fullmatch(r"[A-Z0-9_]+", k):
                d[k] = v.strip()
    return d


DETECT_SCRIPT = PRELUDE + r'''
echo "BOARD=$(cat $R/tmp/sysinfo/board_name 2>/dev/null)"
echo "MODEL=$(cat $R/tmp/sysinfo/model 2>/dev/null)"
. $R/etc/openwrt_release 2>/dev/null
echo "RELEASE=$DISTRIB_RELEASE"
echo "TARGET=$DISTRIB_TARGET"
echo "KERNEL=$(uname -r)"
if command -v apk >/dev/null 2>&1; then echo "PKGMGR=apk"; elif command -v opkg >/dev/null 2>&1; then echo "PKGMGR=opkg"; else echo "PKGMGR="; fi
echo "FREE_KB=$(df -k $R/overlay 2>/dev/null | awk 'NR==2{print $4}')"
[ -x $R/etc/init.d/podkop ] && echo "PODKOP=1" || echo "PODKOP=0"
echo "LANIP=$(uci -q get network.lan.ipaddr | head -n1)"
echo "MAC=$(cat $R/sys/class/net/br-lan/address 2>/dev/null)"
echo "NOW=$(date +%s)"
echo "ROOTFS=$(awk '$2=="/"{t=$3} END{print t}' $R/proc/mounts 2>/dev/null)"
[ -f $R/etc/openwrt_release ] && echo "OPENWRT=1" || echo "OPENWRT=0"
[ -f $R/etc/xiaoqiang_version ] && echo "XIAOMI_STOCK=1" || echo "XIAOMI_STOCK=0"
echo "BOOTID=$(cat $R/proc/sys/kernel/random/boot_id 2>/dev/null)"
'''

BACKUP_PREP = PRELUDE + r'''
D=$R/tmp/rf-bk
rm -rf "$D"; mkdir -p "$D" || { echo "PREP_FAIL"; exit 1; }
if command -v sysupgrade >/dev/null 2>&1 && sysupgrade -b "$D/config.tar.gz" >/dev/null 2>&1; then
  echo "CFG_METHOD=sysupgrade"
else
  tar -czf "$D/config.tar.gz" -C "${R:-/}" etc/config etc/passwd etc/shadow etc/dropbear 2>/dev/null
  echo "CFG_METHOD=tar"
fi
[ -s "$D/config.tar.gz" ] && echo "FILE config.tar.gz"
uci export > "$D/uci-export.txt" 2>/dev/null; [ -s "$D/uci-export.txt" ] && echo "FILE uci-export.txt"
{ cat $R/etc/openwrt_release; echo; cat $R/tmp/sysinfo/model 2>/dev/null; cat $R/tmp/sysinfo/board_name 2>/dev/null; uname -a; date; } > "$D/info.txt" 2>&1
echo "FILE info.txt"
{ apk list -I 2>/dev/null || opkg list-installed 2>/dev/null; } > "$D/packages.txt"; [ -s "$D/packages.txt" ] && echo "FILE packages.txt"
MTD=$(grep -i '"factory"' $R/proc/mtd 2>/dev/null | head -n1 | cut -d: -f1)
if [ -n "$MTD" ] && cat "$R/dev/$MTD" > "$D/factory.bin" 2>/dev/null && [ -s "$D/factory.bin" ]; then echo "FILE factory.bin"; fi
echo "PREP_OK"
'''

BACKUP_FETCH = PRELUDE + r'''
f="$R/tmp/rf-bk/@@NAME@@"
echo "SHA=$(sha256sum "$f" | cut -d' ' -f1)"
echo "SIZE=$(wc -c < "$f" | tr -d ' ')"
echo "B64BEGIN"
base64 "$f"
echo "B64END"
'''

BACKUP_CLEAN = PRELUDE + 'rm -rf "$R/tmp/rf-bk"\necho CLEAN\n'

LAN_SCRIPT = PRELUDE + r'''
uci set network.lan.ipaddr=@@IP@@
uci set network.lan.netmask=@@MASK@@
uci commit network
echo LAN_COMMITTED
nohup sh -c '
  sleep 2
  '"$R"'/etc/init.d/network restart
  sleep 8
  for d in '"$R"'/sys/class/net/lan*; do
    [ -e "$d" ] || continue
    n=${d##*/}; ip link set "$n" down; sleep 1; ip link set "$n" up
  done
' >/dev/null 2>&1 &
exit 0
'''

TIME_SCRIPT = PRELUDE + r'''
date -u -s @@UTC@@ >/dev/null 2>&1 && echo "CLOCK_SET=1" || echo "CLOCK_SET=0"
uci set system.@system[0].timezone='MSK-3'
uci set system.@system[0].zonename='Europe/Moscow'
uci -q set system.ntp.enabled='1'
uci commit system
$R/etc/init.d/system reload >/dev/null 2>&1
$R/etc/init.d/sysntpd restart >/dev/null 2>&1
echo "NOW=$(date +%s)"
echo "TZ=$(date +%Z)"
'''

NET_SCRIPT = PRELUDE + r'''
nslookup github.com >/dev/null 2>&1 && echo "DNS=1" || echo "DNS=0"
echo "WAN=$(uci -q get network.wan.proto)"
'''

PODKOP_INSTALL = PRELUDE + r'''
cd "$R/tmp" || exit 2
rm -f podkop-install.sh
n=0
until wget -q -T 20 -O podkop-install.sh @@URL@@ && [ -s podkop-install.sh ]; do
  n=$((n+1)); [ "$n" -ge 3 ] && { echo "FETCH_FAIL"; exit 3; }; sleep 3
done
yes y | sh podkop-install.sh 2>&1
echo "INSTALL_EXIT=$?"
rm -f podkop-install.sh
[ -x $R/etc/init.d/podkop ] && echo "PODKOP=1" || echo "PODKOP=0"
echo "PODKOP_VER=$( { apk list -I 2>/dev/null | grep '^podkop-' | head -n1; } )"
'''

VPN_SCRIPT = PRELUDE + r'''
uci -q get podkop.main >/dev/null || { echo "NO_MAIN"; exit 4; }
LINK=@@LINK@@
DOMAINS=@@DOMAINS@@
uci set podkop.main.connection_type='proxy'
uci set podkop.main.proxy_config_type='url'
uci set "podkop.main.proxy_string=$LINK"
uci -q delete podkop.main.fully_routed_ips
uci add_list podkop.main.fully_routed_ips=@@NET@@
uci -q delete podkop.direct
uci set podkop.direct='section'
uci set podkop.direct.connection_type='exclusion'
uci set podkop.direct.user_domain_list_type='text'
uci set "podkop.direct.user_domains_text=$DOMAINS"
uci commit podkop
$R/etc/init.d/podkop enable >/dev/null 2>&1
echo "VPN_COMMITTED"
'''

WIFI_SCRIPT = PRELUDE + r'''
SSID=@@SSID@@
KEY=@@KEY@@
RADIOS=$(uci show wireless | sed -n 's/^wireless\.\([^.=]*\)=wifi-device$/\1/p')
[ -n "$RADIOS" ] || { echo "NO_RADIO"; exit 5; }
for r in $RADIOS; do
  uci set "wireless.$r.country=RU"
  uci set "wireless.$r.disabled=0"
  found=0
  for i in $(uci show wireless | sed -n 's/^wireless\.\([^.=]*\)=wifi-iface$/\1/p'); do
    if [ "$(uci -q get "wireless.$i.device")" = "$r" ]; then
      found=1
      uci set "wireless.$i.mode=ap"
      uci set "wireless.$i.network=lan"
      uci set "wireless.$i.ssid=$SSID"
      uci set "wireless.$i.encryption=psk2"
      uci set "wireless.$i.key=$KEY"
      uci -q delete "wireless.$i.disabled"
    fi
  done
  if [ "$found" = 0 ]; then
    i=$(uci add wireless wifi-iface)
    uci set "wireless.$i.device=$r"
    uci set "wireless.$i.mode=ap"
    uci set "wireless.$i.network=lan"
    uci set "wireless.$i.ssid=$SSID"
    uci set "wireless.$i.encryption=psk2"
    uci set "wireless.$i.key=$KEY"
  fi
  echo "RADIO_DONE=$r"
done
uci commit wireless
echo "WIFI_COMMITTED"
'''

ROOTPW_SCRIPT = PRELUDE + r'''
PW=@@PW@@
printf '%s\n%s\n' "$PW" "$PW" | passwd root >/dev/null 2>&1 && echo "PASSWD_OK" || echo "PASSWD_FAIL"
'''

APPLY_SCRIPT = PRELUDE + r'''
$R/etc/init.d/podkop restart >/dev/null 2>&1
wifi reload >/dev/null 2>&1
n=0
while [ "$n" -lt 40 ]; do
  pidof sing-box >/dev/null 2>&1 && break
  n=$((n+1)); sleep 1
done
pidof sing-box >/dev/null 2>&1 && echo "SINGBOX=1" || echo "SINGBOX=0"
'''

VERIFY_SCRIPT = PRELUDE + r'''
echo "SINGBOX=$(pidof sing-box >/dev/null 2>&1 && echo 1 || echo 0)"
echo "ENABLED=$(ls $R/etc/rc.d/S*podkop >/dev/null 2>&1 && echo 1 || echo 0)"
echo "TZ=$(date +%Z)"
echo "NOW=$(date +%s)"
echo "PROXY_SHA=$(uci -q get podkop.main.proxy_string | tr -d '\n' | sha256sum | cut -d' ' -f1)"
echo "FULLY=$(uci -q get podkop.main.fully_routed_ips)"
echo "EXCL_TYPE=$(uci -q get podkop.direct.connection_type)"
echo "EXCL_COUNT=$(uci -q get podkop.direct.user_domains_text | grep -c .)"
echo "SSID_SHA=$(uci -q get 'wireless.@wifi-iface[0].ssid' | tr -d '\n' | sha256sum | cut -d' ' -f1)"
echo "KEY_SHA=$(uci -q get 'wireless.@wifi-iface[0].key' | tr -d '\n' | sha256sum | cut -d' ' -f1)"
echo "COUNTRY=$(uci -q get wireless.radio0.country)"
echo "WIFI_UP=$(wifi status 2>/dev/null | grep -c '"up": true')"
echo "WIFI_RADIOS=$(uci show wireless | grep -c '=wifi-device$')"
echo "LANIP=$(uci -q get network.lan.ipaddr | head -n1)"
'''


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ───────────────────────── бэкап ─────────────────────────

def take_backup(tr, dest, tag, log=lambda s: None, require=()):
    """Снимает копию конфигурации роутера и ПРОВЕРЯЕТ её: хэш на роутере == хэш на ПК, архив читается,
    внутри есть etc/config/network. Любая неудача на обязательных файлах — StageError."""
    d = Path(dest) / tag
    d.mkdir(parents=True, exist_ok=True)
    code, out = tr.run(BACKUP_PREP, timeout=120)
    if code != 0 or "PREP_OK" not in out:
        raise StageError("Роутер не смог подготовить резервную копию", out.strip()[-300:])
    files = [ln.split(None, 1)[1].strip() for ln in out.splitlines() if ln.startswith("FILE ")]
    if "config.tar.gz" not in files:
        raise StageError("Не получилось собрать архив настроек (config.tar.gz)", "")
    for need_file in require:
        if need_file not in files:
            raise StageError(f"Не удалось снять {need_file} — без него не продолжаю",
                             "Этот раздел нужен для восстановления роутера.")
    manifest = {"tag": tag, "taken_at": now().isoformat(timespec="seconds"), "files": {},
                "method": _kv(out).get("CFG_METHOD", "")}
    for name in files:
        if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
            continue
        code, out2 = tr.run(BACKUP_FETCH.replace("@@NAME@@", name), timeout=180)
        kv = _kv(out2.split("B64BEGIN")[0])
        m = re.search(r"B64BEGIN\n(.*?)B64END", out2, re.S)
        if code != 0 or not m or "SHA" not in kv:
            raise StageError(f"Не удалось скачать {name} с роутера", out2.strip()[-200:])
        try:
            data = base64.b64decode(re.sub(r"\s+", "", m.group(1)))
        except Exception as exc:
            raise StageError(f"{name}: повреждена передача ({exc})")
        if len(data) != int(kv.get("SIZE", "-1")):
            raise StageError(f"{name}: размер не совпал (роутер {kv.get('SIZE')} б, получено {len(data)} б)")
        got = hashlib.sha256(data).hexdigest()
        if got != kv["SHA"]:
            raise StageError(f"{name}: хэш не совпал — копия повреждена при передаче")
        if not data and name == "config.tar.gz":
            raise StageError("Архив настроек пустой")
        path = d / name
        path.write_bytes(data)
        try:
            path.chmod(0o600)
        except OSError:
            pass
        manifest["files"][name] = {"sha256": got, "bytes": len(data)}
        log(f"   {name}: {len(data)} б, sha256 {got[:12]}… ✓")
    # содержимое архива
    try:
        with tarfile.open(d / "config.tar.gz", "r:gz") as tf:
            names = {(m.name[2:] if m.name.startswith("./") else m.name): m for m in tf.getmembers()}
            need = "etc/config/network"
            if need not in names or names[need].size <= 0:
                raise StageError("В архиве нет etc/config/network — копия бесполезна")
            manifest["config_members"] = len(names)
    except tarfile.TarError as exc:
        raise StageError(f"Архив настроек не читается: {exc}")
    (d / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    tr.run(BACKUP_CLEAN, timeout=20)
    manifest["dir"] = str(d)
    manifest["factory"] = "factory.bin" in manifest["files"]
    return manifest


# ───────────────────────── основной сценарий ─────────────────────────

class Hooks:
    """Что ядро просит у окружения. GUI подставляет реальные функции."""
    def renew_dhcp(self):
        pass

    def pc_exit_ip(self):
        """IP, с которого ПК выходит в интернет (None — не получилось)."""
        try:
            with urllib.request.urlopen("https://api.ipify.org", timeout=8) as r:
                return r.read().decode().strip()
        except Exception:
            return None


class Job:
    NET_WAIT = 40
    LAN_WAIT = 150
    FLASH_WAIT = 420
    FLASH_PAUSE = 8

    def __init__(self, params, transport_factory, hooks=None, emit=None, cancel=None):
        self.p = params
        self.factory = transport_factory
        self.hooks = hooks or Hooks()
        self._emit = emit or (lambda ev: None)
        self.cancel = cancel or threading.Event()
        self.tr = None
        self.host = None
        self.info = {}
        self.profile = None
        self.state = "openwrt"
        self.link = None
        self.root_pw = params.password
        self.new_root_pw = ""
        self.warnings = []
        self.timeline = []
        self.backups = {}
        self.checks = []
        self.status = "running"
        self.podkop_version = ""
        self.t_start = None
        self.started = None
        self.outdir = None

    # — события —
    def log(self, text):
        self._emit({"type": "log", "text": text})

    def _stage(self, sid, status, note=""):
        self._emit({"type": "stage", "id": sid, "status": status, "note": note})

    def _check_cancel(self):
        if self.cancel.is_set():
            raise Cancelled()

    def run_remote(self, script, timeout=60, stream=False):
        self._check_cancel()
        cb = (lambda ln: self.log("   " + ln)) if stream else None
        return self.tr.run(script, timeout=timeout, on_line=cb)

    # — запуск —
    def run(self):
        p = self.p
        self.started = now()
        self.t_start = time.monotonic()
        try:
            self.link = resolve_subscription(p.subscription)
            errs = validate_wifi(p.ssid, p.wifi_key)
            if errs:
                raise StageError(" ".join(errs))
        except (ValueError, StageError) as exc:
            msg = exc.msg if isinstance(exc, StageError) else str(exc)
            self.status = "failed"
            self._emit({"type": "done", "status": "failed", "message": msg, "dir": ""})
            return self
        slug = re.sub(r"[^\w.-]+", "_", p.ssid, flags=re.U).strip("_")[:40] or "client"
        self.outdir = Path(p.out_root) / "clients" / f"{stamp_for_name(self.started)}_{slug}"
        self.outdir.mkdir(parents=True, exist_ok=True)
        self.log(f"Старт {self.started.strftime('%d.%m.%Y %H:%M:%S')} МСК · папка: {self.outdir}")
        self.log(f"VPN-сервер: {self.link['host']}:{self.link['port']} "
                 f"({self.link['type']}/{self.link['security'] or '—'}), «{self.link['name']}»")
        fatal = None
        for sid, title in STAGES:
            t0 = time.monotonic()
            started = now()
            self._stage(sid, "run")
            self.log(f"▶ {title}")
            status, note = "ok", ""
            try:
                self._check_cancel()
                note = getattr(self, "st_" + sid)() or ""
            except Cancelled:
                status, note, fatal = "fail", "остановлено пользователем", "Остановлено пользователем."
            except StageError as exc:
                if sid in ("backup_after", "report"):
                    status, note = "warn", exc.msg
                    self.warnings.append(f"{title}: {exc.msg}")
                else:
                    status, note = "fail", exc.msg + (f" — {exc.hint}" if exc.hint else "")
                    fatal = exc.msg + (f"\n{exc.hint}" if exc.hint else "")
            except TransportError as exc:
                status, note = "fail", f"связь с роутером потеряна: {exc}"
                fatal = note
            except Exception as exc:  # непредвиденное — не молчим
                status, note = "fail", f"внутренняя ошибка: {exc!r}"
                fatal = note
            dur = time.monotonic() - t0
            self.timeline.append({"id": sid, "title": title, "status": status, "note": note,
                                  "start": fmt_time(started), "end": fmt_time(now()), "seconds": round(dur, 1)})
            self._stage(sid, status, f"{note}  ·  {fmt_dur(dur)}" if note else fmt_dur(dur))
            self.log(f"{'✓' if status == 'ok' else '!' if status == 'warn' else '✗'} {title} — "
                     f"{note or 'готово'} ({fmt_dur(dur)})")
            if fatal:
                break
        if fatal:
            self.status = "failed"
            self._write_report(fatal)  # отчёт нужен и при провале
        else:
            self.status = "warn" if self.warnings else "ok"
        total = time.monotonic() - self.t_start
        self._emit({"type": "done", "status": self.status, "message": fatal or "",
                    "dir": str(self.outdir), "seconds": total, "ssid": p.ssid,
                    "wifi_key": p.wifi_key, "root_pw": self.new_root_pw,
                    "warnings": list(self.warnings)})
        try:
            if self.tr:
                self.tr.close()
        except Exception:
            pass
        return self

    # — этапы —
    def _passwords(self):
        out = []
        for pw in (self.root_pw, "", "root"):
            if pw not in out:
                out.append(pw)
        return out

    def st_connect(self):
        hosts = [self.p.host] if self.p.host else list(DEFAULT_HOSTS)
        errs = []
        for h in hosts:
            try:
                self.tr = self.factory(h, self._passwords())
                self.host = h
                return f"{h}"
            except AuthError:
                raise StageError(f"Роутер {h} найден, но пароль не подошёл",
                                 "Введите текущий root-пароль в поле «Пароль» (у свежего OpenWrt он пустой).")
            except TransportError as exc:
                errs.append(str(exc))
        raise StageError("Роутер не отвечает по SSH",
                         "Проверьте кабель (в LAN-порт), питание, что ПК получил адрес 192.168.1.x/50.x. " + "; ".join(errs))

    def st_detect(self):
        code, out = self.run_remote(DETECT_SCRIPT, timeout=30)
        info = _kv(out)
        self.info = info
        state = device_state(info)
        self.state = state
        if state == "stock":
            raise StageError("Роутер на заводской прошивке Xiaomi — по SSH он есть, но OpenWrt ещё не стоит",
                             "Один ручной шаг: XMiR-Patcher → пункт 2 → пункт 7 (в папке firmware лежит файл "
                             f"{FW_INITRAMFS}; кнопка «Образы для XMiR» его скачает). Когда роутер "
                             "перезагрузится в OpenWrt, нажмите «Запустить» снова — дальше всё сама.")
        if not info.get("BOARD"):
            raise StageError("Роутер не сообщил модель", "Это точно OpenWrt?")
        prof = match_profile(info["BOARD"], info.get("MODEL", ""))
        if not prof:
            raise StageError(f"Неизвестная модель: {info['BOARD']} ({info.get('MODEL', '')})",
                             "Её нет в списке программы — ничего не меняю.")
        if not prof.supported:
            raise StageError(f"Эту модификацию не настраиваю: {info['BOARD']}", prof.refuse_reason)
        chosen = profile_by_title(self.p.model_title)
        if self.p.model_title != AUTO_TITLE and chosen and chosen.key != prof.key:
            raise StageError(f"Выбрано «{chosen.title}», а подключён «{prof.title}»",
                             "Выберите правильную модель или «Определить автоматически». Ничего не изменено.")
        self.profile = prof
        if state == "initramfs":
            return f"{prof.title} · OpenWrt во временной памяти (initramfs) → нужна прошивка"
        self._check_openwrt_ready()
        return f"{prof.title} · OpenWrt {info['RELEASE']} · {info.get('MAC', '')}"

    def _check_openwrt_ready(self):
        info = self.info
        if not info.get("RELEASE", "").startswith("25."):
            raise StageError(f"Прошивка {info.get('RELEASE') or '?'} — программа работает только с OpenWrt 25.x",
                             "Обновите/перепрошейте роутер.")
        if info.get("PKGMGR") != "apk":
            raise StageError("На роутере нет apk (нужен OpenWrt 25.x)", "")
        free = int(info.get("FREE_KB") or 0)
        if info.get("PODKOP") != "1" and free < MIN_FREE_KB:
            raise StageError(f"Мало места на роутере: {free // 1024} МБ свободно, нужно ≥ {MIN_FREE_KB // 1024} МБ", "")

    firmware_fetch = staticmethod(fetch_firmware)

    def st_firmware(self):
        if self.state != "initramfs":
            return "уже стоит постоянная OpenWrt — пропуск"
        # 1. образ: свой файл или официальный с проверкой SHA-256
        fwdir = Path(self.p.out_root) / "firmware"
        if self.p.firmware_path:
            path = Path(self.p.firmware_path)
            if not path.is_file() or path.suffix.lower() != ".bin":
                raise StageError("Свой файл прошивки не найден или это не *.bin (нужен sysupgrade)", str(path))
            self.log(f"   свой образ: {path.name}, sha256 {_file_sha256(path)[:16]}… (проверит роутер)")
        else:
            path = self.firmware_fetch(fwdir, FW_SYSUPGRADE, self.log)
        data = path.read_bytes()
        local_sha = hashlib.sha256(data).hexdigest()
        if len(data) < 4 * 1024 * 1024:
            raise StageError("Образ слишком маленький — это не прошивка", f"{len(data)} байт")
        # 2. страховка: раздел Factory и настройки до прошивки (обязательно)
        m = take_backup(self.tr, self.outdir, "backup_stock", self.log, require=("factory.bin",))
        self.backups["stock"] = m
        # 3. заливка и сверка на роутере
        self.log(f"   заливаю {len(data) // 1024 // 1024} МБ на роутер…")
        self._check_cancel()
        self.tr.put_file("/tmp/rf-fw.bin", data)
        code, out = self.run_remote(PRELUDE + 'echo "SHA=$(sha256sum "$R/tmp/rf-fw.bin" | cut -d" " -f1)"\n'
                                    'echo "BOOTID=$(cat $R/proc/sys/kernel/random/boot_id 2>/dev/null)"\n', timeout=60)
        kv = _kv(out)
        if kv.get("SHA") != local_sha:
            raise StageError("Образ на роутере не совпал с исходным (сбой передачи) — прошивку не запускаю", "")
        old_boot = kv.get("BOOTID", "")
        # 4. проверка роутером: подходит ли образ именно этой плате
        code, out = self.run_remote(PRELUDE + 'sysupgrade -T "$R/tmp/rf-fw.bin" 2>&1; echo "TEST_EXIT=$?"\n', timeout=60)
        if "TEST_EXIT=0" not in out:
            raise StageError("Роутер отклонил образ при проверке (sysupgrade -T) — прошивку не запускаю",
                             out.strip()[-300:])
        # 5. прошивка. Дальше пути назад нет — до этого момента отмена безопасна.
        self._check_cancel()
        self.log("   ⚠ запускаю sysupgrade — НЕ выключайте роутер")
        self.run_remote(PRELUDE + 'nohup sh -c \'sleep 2; sysupgrade -n "\'"$R"\'/tmp/rf-fw.bin"\' >/dev/null 2>&1 &\nexit 0\n',
                        timeout=20)
        try:
            self.tr.close()
        except Exception:
            pass
        self.tr = None
        deadline = time.monotonic() + self.FLASH_WAIT
        time.sleep(self.FLASH_PAUSE)
        last = ""
        while time.monotonic() < deadline:
            try:
                tr = self.factory(self.host, [""])
            except AuthError:
                raise StageError("После прошивки роутер просит пароль — это не чистая OpenWrt", "")
            except TransportError as exc:
                last = str(exc)
                time.sleep(3)
                continue
            try:
                code, out = tr.run(DETECT_SCRIPT, timeout=30)
            except TransportError as exc:
                last = str(exc)
                tr.close()
                time.sleep(3)
                continue
            info = _kv(out)
            if info.get("BOOTID") and info.get("BOOTID") == old_boot:
                tr.close()          # ещё старая система, перезагрузка не началась
                time.sleep(3)
                continue
            self.tr, self.info = tr, info
            break
        else:
            raise StageError("Роутер не вернулся после прошивки за отведённое время",
                             "Подождите ещё 3–5 минут; если красный индикатор — нужен аварийный режим (TFTP). " + last)
        self.state = device_state(info)
        if self.state != "openwrt":
            raise StageError(f"После прошивки роутер в состоянии «{self.state}», а не в постоянной OpenWrt", "")
        self._check_openwrt_ready()
        return f"OpenWrt {info.get('RELEASE', '?')} установлена, sha256 {local_sha[:12]}…"

    def st_backup_before(self):
        m = take_backup(self.tr, self.outdir, "backup_before", self.log)
        self.backups["before"] = m
        return f"{len(m['files'])} файлов" + (", раздел Factory ✓" if m.get("factory") else ", Factory не снят")

    def st_lan(self):
        cur = (self.info.get("LANIP") or "").split("/")[0]
        if cur == LAN_IP:
            return "уже 192.168.50.1"
        self.log(f"   меняю LAN {cur or '?'} → {LAN_IP}/24 (иначе конфликт с домашним роутером 192.168.1.x)")
        code, out = self.run_remote(LAN_SCRIPT.replace("@@IP@@", sh_quote(LAN_IP)).replace("@@MASK@@", sh_quote(LAN_MASK)),
                                    timeout=30)
        if "LAN_COMMITTED" not in out:
            raise StageError("Не удалось записать новый LAN-адрес", out.strip()[-200:])
        try:
            self.tr.close()
        except Exception:
            pass
        self.tr = None
        deadline = time.monotonic() + self.LAN_WAIT
        renewed = False
        last = ""
        time.sleep(1.5)
        while time.monotonic() < deadline:
            self._check_cancel()
            try:
                self.tr = self.factory(LAN_IP, self._passwords())
                self.host = LAN_IP
                return "переехали на 192.168.50.1"
            except AuthError:
                raise StageError("После смены адреса пароль не подошёл", "")
            except TransportError as exc:
                last = str(exc)
                if not renewed and time.monotonic() > deadline - self.LAN_WAIT + 20:
                    self.hooks.renew_dhcp()
                    renewed = True
                time.sleep(3)
        raise StageError("Подсеть сменена, но ПК не видит роутер на 192.168.50.1",
                         "Выдерните и вставьте кабель (или выполните ipconfig /renew) и нажмите «Запустить» снова — "
                         "уже сделанное повторно не ломается. " + last)

    def st_time(self):
        utc = int(time.time())
        code, out = self.run_remote(TIME_SCRIPT.replace("@@UTC@@", sh_quote(f"@{utc}")), timeout=40)
        kv = _kv(out)
        if kv.get("TZ") not in ("MSK", "+03"):
            self.warnings.append(f"Часовой пояс на роутере показывает «{kv.get('TZ')}», ожидался MSK")
        drift = abs(int(kv.get("NOW", "0") or 0) - utc)
        if drift > 120:
            raise StageError(f"Часы роутера отстают от ПК на {drift} с — TLS при установке работать не будет", "")
        return f"MSK, часы сверены ({drift} с)"

    def st_net(self):
        deadline = time.monotonic() + self.NET_WAIT
        kv = {}
        while time.monotonic() < deadline:
            code, out = self.run_remote(NET_SCRIPT, timeout=30)
            kv = _kv(out)
            if kv.get("DNS") == "1":
                return f"DNS ✓, WAN {kv.get('WAN') or '?'}"
            time.sleep(4)
        raise StageError("У роутера нет интернета (github.com не резолвится)",
                         "Подключите кабель домашнего роутера в WAN-порт (синий) и проверьте, что там есть интернет.")

    def st_podkop(self):
        if self.info.get("PODKOP") == "1":
            return "уже установлен"
        code, out = self.run_remote(PODKOP_INSTALL.replace("@@URL@@", sh_quote(PODKOP_INSTALL_URL)),
                                    timeout=900, stream=True)
        kv = _kv(out)
        if "FETCH_FAIL" in out:
            raise StageError("Не скачался установщик Podkop с GitHub", "Нет доступа к raw.githubusercontent.com.")
        if kv.get("PODKOP") != "1":
            raise StageError("Podkop не установился", out.strip()[-300:])
        self.podkop_version = kv.get("PODKOP_VER", "")
        return self.podkop_version or "установлен"

    def st_vpn(self):
        domains = load_exclusions((self.link["host"],))
        script = (VPN_SCRIPT.replace("@@LINK@@", sh_quote(self.link["link"]))
                  .replace("@@DOMAINS@@", sh_quote("\n".join(domains)))
                  .replace("@@NET@@", sh_quote(LAN_NET)))
        code, out = self.run_remote(script, timeout=40)
        if "NO_MAIN" in out:
            raise StageError("В конфиге Podkop нет секции main", "Версия Podkop изменила формат — нужна проверка программы.")
        if "VPN_COMMITTED" not in out:
            raise StageError("Настройки Podkop не записались", out.strip()[-200:])
        return f"{len(domains)} доменов-исключений, весь LAN {LAN_NET} через VPN"

    def st_wifi(self):
        script = WIFI_SCRIPT.replace("@@SSID@@", sh_quote(self.p.ssid)).replace("@@KEY@@", sh_quote(self.p.wifi_key))
        code, out = self.run_remote(script, timeout=40)
        if "NO_RADIO" in out:
            raise StageError("На роутере не найдено Wi-Fi радио", "")
        if "WIFI_COMMITTED" not in out:
            raise StageError("Настройки Wi-Fi не записались", out.strip()[-200:])
        n = out.count("RADIO_DONE=")
        return f"«{self.p.ssid}» на {n} диапазонах, WPA2"

    def st_system(self):
        if not self.p.set_root_password:
            return "пропущено"
        newpw = gen_password()
        code, out = self.run_remote(ROOTPW_SCRIPT.replace("@@PW@@", sh_quote(newpw)), timeout=30)
        if "PASSWD_OK" not in out:
            raise StageError("Не удалось сменить root-пароль", "Роутер остался с прежним паролем.")
        # проверяем новым подключением, прежде чем закрыть старое
        try:
            tr2 = self.factory(self.host, [newpw])
        except TransportError as exc:
            raise StageError(f"Root-пароль изменён на {newpw}, но войти с ним не вышло ({exc})",
                             "Запишите этот пароль. Если не подойдёт — сброс через failsafe.")
        try:
            self.tr.close()
        except Exception:
            pass
        self.tr = tr2
        self.root_pw = newpw
        self.new_root_pw = newpw
        return "новый root-пароль сохранён в отчёте"

    def st_apply(self):
        code, out = self.run_remote(APPLY_SCRIPT, timeout=180, stream=False)
        if "SINGBOX=1" not in out:
            raise StageError("Podkop (sing-box) не запустился после настройки",
                             "Проверьте ссылку VPN: журнал в LuCI → Services → Podkop → Диагностика.")
        return "Podkop запущен, Wi-Fi перечитан"

    def st_verify(self):
        code, out = self.run_remote(VERIFY_SCRIPT, timeout=40)
        kv = _kv(out)
        want_proxy = sha(self.link["link"])
        want_ssid, want_key = sha(self.p.ssid), sha(self.p.wifi_key)
        radios = int(kv.get("WIFI_RADIOS") or 0)
        checks = [
            ("Podkop/sing-box запущен", kv.get("SINGBOX") == "1", True),
            ("Podkop в автозапуске", kv.get("ENABLED") == "1", True),
            ("Ссылка VPN записана точно", kv.get("PROXY_SHA") == want_proxy, True),
            ("Весь LAN через VPN", LAN_NET in kv.get("FULLY", ""), True),
            ("Исключения РФ", kv.get("EXCL_TYPE") == "exclusion" and int(kv.get("EXCL_COUNT") or 0) > 50, True),
            ("SSID записан точно", kv.get("SSID_SHA") == want_ssid, True),
            ("Пароль Wi-Fi записан точно", kv.get("KEY_SHA") == want_key, True),
            ("Страна Wi-Fi RU", kv.get("COUNTRY") == "RU", True),
            ("Wi-Fi радио подняты", radios > 0 and int(kv.get("WIFI_UP") or 0) >= radios, False),
            ("Часовой пояс МСК", kv.get("TZ") in ("MSK", "+03"), False),
            ("LAN 192.168.50.1", (kv.get("LANIP") or "").split("/")[0] == LAN_IP, True),
        ]
        # проверка «глазами ПК»: если ПК сидит за этим роутером, внешний IP = IP VPN-сервера
        srv = self.link["host"]
        try:
            srv_ip = srv if re.fullmatch(r"[0-9.]+", srv) else socket.gethostbyname(srv)
        except OSError:
            srv_ip = None
        exit_ip = None
        for _ in range(4):
            exit_ip = self.hooks.pc_exit_ip()
            if exit_ip:
                break
            time.sleep(3)
        if exit_ip and srv_ip:
            checks.append((f"Выход ПК через VPN ({exit_ip})", exit_ip == srv_ip, False))
        else:
            checks.append(("Выход ПК через VPN (нет ответа сервиса IP)", False, False))
        self.checks = [{"name": n, "ok": ok, "hard": hard} for n, ok, hard in checks]
        for n, ok, hard in checks:
            self.log(f"   {'✓' if ok else '✗' if hard else '!'} {n}")
        hard_bad = [n for n, ok, hard in checks if hard and not ok]
        if hard_bad:
            raise StageError("Проверка не прошла: " + "; ".join(hard_bad), "Копия «до» сохранена — можно откатить.")
        soft_bad = [n for n, ok, hard in checks if not hard and not ok]
        if soft_bad:
            self.warnings.append("Не подтверждено: " + "; ".join(soft_bad))
            return "основное ✓; не подтверждено: " + "; ".join(soft_bad)
        return f"{len(checks)}/{len(checks)} ✓"

    def st_backup_after(self):
        m = take_backup(self.tr, self.outdir, "backup_after", self.log)
        self.backups["after"] = m
        return f"{len(m['files'])} файлов"

    def st_report(self):
        self._write_report("")
        return str(self.outdir)

    # — отчёт —
    def _write_report(self, fatal):
        if not self.outdir:
            return
        total = time.monotonic() - self.t_start if self.t_start else 0
        link = self.link or {}
        masked = ""
        if link:
            masked = f"vless://***@{link['host']}:{link['port']}  ({link['type']}/{link['security'] or '—'})"
        status = "failed" if fatal else ("warn" if self.warnings else "ok")
        data = {
            "program": f"RouterForge {VERSION}",
            "started_msk": self.started.isoformat(timespec="seconds") if self.started else "",
            "finished_msk": now().isoformat(timespec="seconds"),
            "total_seconds": round(total, 1),
            "status": status,
            "fatal": fatal,
            "warnings": self.warnings,
            "router": {"host": self.host, **{k: self.info.get(k, "") for k in ("BOARD", "MODEL", "RELEASE", "TARGET", "KERNEL", "MAC")}},
            "profile": self.profile.title if self.profile else "",
            "podkop": self.podkop_version or ("уже стоял" if self.info.get("PODKOP") == "1" else ""),
            "vpn": masked,
            "ssid": self.p.ssid,
            "checks": self.checks,
            "timeline": self.timeline,
            "backups": {k: {"dir": v["dir"], "files": v["files"], "factory": v["factory"]} for k, v in self.backups.items()},
        }
        (self.outdir / "report.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        secrets_txt = [
            f"Клиент: {self.p.ssid}",
            f"Wi-Fi: {self.p.ssid} / {self.p.wifi_key}",
            f"Root-пароль роутера: {self.new_root_pw or '(не менялся)'}",
            f"Адрес роутера: http://{LAN_IP}",
            f"VPN-ссылка: {link.get('link', '')}",
            "",
            "ФАЙЛ СЕКРЕТНЫЙ: не отправляйте клиенту и не публикуйте.",
        ]
        sp = self.outdir / "secrets.txt"
        sp.write_text("\n".join(secrets_txt), encoding="utf-8")
        try:
            sp.chmod(0o600)
        except OSError:
            pass
        lines = [
            f"RouterForge {VERSION} — отчёт", "",
            f"Статус: {status.upper()}",
            f"Начало: {self.started.strftime('%d.%m.%Y %H:%M:%S')} МСК   Всего: {fmt_dur(total)}",
            f"Модель: {data['profile'] or '?'}  ·  {self.info.get('BOARD', '')}  ·  MAC {self.info.get('MAC', '')}",
            f"OpenWrt {self.info.get('RELEASE', '')}  ·  Podkop {data['podkop']}",
            f"VPN: {masked}", f"Сеть: {self.p.ssid}", ""]
        for t in self.timeline:
            mark = {"ok": "✓", "warn": "!", "fail": "✗"}.get(t["status"], "·")
            lines.append(f"{t['start']}–{t['end']}  {mark} {t['title']}  ({fmt_dur(t['seconds'])})  {t['note']}")
        if fatal:
            lines += ["", "ОШИБКА: " + fatal]
        if self.warnings:
            lines += ["", "ПРЕДУПРЕЖДЕНИЯ:"] + [" - " + w for w in self.warnings]
        (self.outdir / "report.txt").write_text("\n".join(lines), encoding="utf-8")
        # общий журнал
        try:
            jp = Path(self.p.out_root) / "journal.csv"
            new = not jp.exists()
            with open(jp, "a", newline="", encoding="utf-8-sig") as fh:
                w = csv.writer(fh, delimiter=";")
                if new:
                    w.writerow(["Время (МСК)", "Статус", "Сеть", "Модель", "MAC", "OpenWrt", "VPN-сервер", "Минут", "Папка"])
                w.writerow([self.started.strftime("%Y-%m-%d %H:%M:%S") if self.started else "", status, self.p.ssid,
                            data["profile"], self.info.get("MAC", ""), self.info.get("RELEASE", ""),
                            f"{link.get('host', '')}:{link.get('port', '')}", round(total / 60, 1), self.outdir.name])
        except OSError:
            pass


def quick_detect(factory, password="", host=""):
    """Кнопка «Определить»: подключиться, прочитать плату, ничего не меняя. Возвращает (profile|None, info, host)."""
    hosts = [host] if host else list(DEFAULT_HOSTS)
    errs = []
    for h in hosts:
        try:
            tr = factory(h, [password, "", "root"] if password else ["", "root"])
        except AuthError:
            raise StageError(f"Роутер {h} найден, но пароль не подошёл", "Введите root-пароль.")
        except TransportError as exc:
            errs.append(str(exc))
            continue
        try:
            code, out = tr.run(DETECT_SCRIPT, timeout=30)
        finally:
            tr.close()
        info = _kv(out)
        info["STATE"] = device_state(info)
        return match_profile(info.get("BOARD", ""), info.get("MODEL", "")), info, h
    raise StageError("Роутер не отвечает по SSH", "; ".join(errs))
