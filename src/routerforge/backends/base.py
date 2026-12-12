"""Backend interface: a VPN/routing package on the router (Forkop, Podkop)."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from ..devices import PRELUDE
from ..util import parse_kv, sh_quote


@dataclass
class VpnSpec:
    kind: str                      # "link" (one server) | "subscription" (URL consumed by the backend)
    link: str = ""                 # server link when kind == "link"
    subscription: str = ""         # subscription URL when kind == "subscription"
    lan_net: str = "192.168.50.0/24"
    domains: list = field(default_factory=list)   # these bypass the VPN
    server_host: str = ""
    model: str = ""              # router model, sent to subscription panels
    release: str = ""            # OpenWrt release
    hwid: str = ""                # stable per-router id for panels that limit devices
    fresh: bool = False           # first setup: remove foreign connection sections first
    exclusion_section: str = ""   # maintenance: name of the router's existing bypass section (replaces the template's)


@dataclass
class Check:
    key: str          # i18n key suffix or literal
    ok: bool
    hard: bool = True
    args: dict = field(default_factory=dict)


def sha_line(label: str, uci_path: str) -> str:
    """Router-side: print the hash of exactly what `uci get` returns (trailing newlines stripped)."""
    return f'''echo "{label}=$(printf '%s' "$(uci -q get {uci_path})" | sha256sum | cut -d' ' -f1)"'''


def make_hwid(mac: str, fallback: str = "router") -> str:
    """Stable per-router id derived from the MAC, e.g. '0a02-2054-55eb-6c96' (same router -> same id)."""
    h = hashlib.sha256((mac or fallback).lower().encode()).hexdigest()[:16]
    return "-".join(h[i:i + 4] for i in range(0, 16, 4))


def cfg_label(key: str) -> str:
    """Label printed by the router (parse_kv only accepts upper case)."""
    return "CFG_" + key.upper().replace(".", "__").replace("-", "_")


def want_hash(value: str) -> str:
    return hashlib.sha256(value.rstrip("\n").encode("utf-8")).hexdigest()


class Backend:
    name = "base"
    package = ""
    process = "sing-box"
    verified = True

    # ---- installation -------------------------------------------
    def install_url(self, ref: str) -> str:
        raise NotImplementedError

    def install_script(self, ref: str) -> str:
        url = self.install_url(ref)
        return PRELUDE + f'''
cd "$R/tmp" || exit 2
rm -f rf-install.sh
n=0
until wget -q -T 20 -O rf-install.sh {sh_quote(url)} && [ -s rf-install.sh ]; do
  n=$((n+1)); [ "$n" -ge 3 ] && {{ echo "FETCH_FAIL"; exit 3; }}; sleep 3
done
yes y | sh rf-install.sh 2>&1
echo "INSTALL_EXIT=$?"
rm -f rf-install.sh
[ -x $R/etc/init.d/{self.package} ] && echo "INSTALLED=1" || echo "INSTALLED=0"
echo "PKG_VER=$( {{ apk list -I 2>/dev/null | grep '^{self.package}-' | head -n1; opkg list-installed 2>/dev/null | grep '^{self.package} ' | head -n1; }} | head -n1 )"
'''

    def version_script(self) -> str:
        return PRELUDE + f'''
echo "INSTALLED=$([ -x $R/etc/init.d/{self.package} ] && echo 1 || echo 0)"
echo "PKG_VER=$( {{ apk list -I 2>/dev/null | grep '^{self.package}-' | head -n1; opkg list-installed 2>/dev/null | grep '^{self.package} ' | head -n1; }} | head -n1 )"
'''

    # ---- configuration ------------------------------------------
    def configure(self, spec: VpnSpec):
        """-> (script, expected) ; the script prints VPN_COMMITTED on success."""
        raise NotImplementedError

    def verify_script(self, expected: dict) -> str:
        paths = "\n".join(sha_line(cfg_label(k), f"{self.package}.{k}") for k in expected)
        return PRELUDE + f'''
echo "SERVICE=$(pidof {self.process} >/dev/null 2>&1 && echo 1 || echo 0)"
echo "ENABLED=$(ls $R/etc/rc.d/S*{self.package} >/dev/null 2>&1 && echo 1 || echo 0)"
{paths}
{self.extra_verify()}
'''

    def extra_verify(self) -> str:
        return ""

    def verify(self, kv: dict, expected: dict, spec: VpnSpec) -> list:
        checks = [Check("chk.service", kv.get("SERVICE") == "1"),
                  Check("chk.autostart", kv.get("ENABLED") == "1")]
        bad = [k for k, v in expected.items()
               if kv.get(cfg_label(k)) != want_hash(v)]
        checks.append(Check("chk.config", not bad, True, {"bad": ", ".join(bad)}))
        return checks

    # ---- runtime ------------------------------------------------
    def apply_script(self, wait: int = 40) -> str:
        """Reload the service and wait until the process runs (Forkop reloads asynchronously)."""
        return PRELUDE + f'''
$R/etc/init.d/{self.package} restart >/dev/null 2>&1
n=0
while [ "$n" -lt {wait} ]; do
  pidof {self.process} >/dev/null 2>&1 && break
  n=$((n+1)); sleep 1
done
pidof {self.process} >/dev/null 2>&1 && echo "SERVICE=1" || echo "SERVICE=0"
'''

    # ---- maintenance --------------------------------------------
    def domains_location(self):
        """(uci section, option, format) of the exclusion list, format: space|lines|list."""
        raise NotImplementedError

    # Which section carries the exclusion list. Podkop / templates: a fixed one (domains_location).
    # Forkop overrides sections_script / pick_exclusion_section to look at the router instead.
    def sections_script(self) -> str:
        return ""                    # empty = the section is fixed, nothing to discover

    def parse_sections(self, out: str) -> list:
        return []

    def pick_exclusion_section(self, sections: list):
        """-> (section name | None, exists). None = use domains_location()'s own section."""
        return None, True

    def create_section_script(self, name: str) -> str:
        return ""

    def get_domains_script(self, section: str | None = None) -> str:
        sec, opt, _ = self.domains_location()
        sec = section or sec
        return PRELUDE + f'echo "DOMAINS_BEGIN"\nuci -q get {self.package}.{sec}.{opt}\necho "DOMAINS_END"\n'

    def parse_domains(self, out: str) -> list:
        _, _, fmt = self.domains_location()
        body = out.split("DOMAINS_BEGIN", 1)[-1].split("DOMAINS_END", 1)[0].strip("\n")
        items = body.split() if fmt in ("space", "list") else body.splitlines()
        return [x.strip() for x in items if x.strip() and not x.strip().startswith("#")]

    def set_domains_script(self, domains: list, section: str | None = None, create: bool = False) -> str:
        sec, opt, fmt = self.domains_location()
        sec = section or sec
        ref = f"{self.package}.{sec}.{opt}"
        if fmt == "list":
            body = f"uci -q delete {ref}\n" + "".join(f"uci add_list {ref}={sh_quote(d)}\n" for d in domains)
        else:
            sep = " " if fmt == "space" else "\n"
            body = f"uci set {ref}={sh_quote(sep.join(domains))}\n"
        pre = self.create_section_script(sec) if create else ""
        return PRELUDE + pre + body + f"uci commit {self.package}\necho DOMAINS_COMMITTED\n"
