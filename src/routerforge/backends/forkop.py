"""Forkop backend (https://github.com/ushan0v/forkop) - template driven."""
from __future__ import annotations

from ..errors import StageError
from ..settings import DATA, Settings
from . import uci_template as U
from .base import Backend, Check, VpnSpec
from ..devices import PRELUDE
from ..util import sh_quote


class ForkopBackend(Backend):
    name = "forkop"
    package = "forkop"
    INSTALL = "https://raw.githubusercontent.com/ushan0v/forkop/{ref}/install.sh"
    MERGE_SECTIONS = ("settings",)        # package-wide settings: set our options, keep the rest
    OWNED_TYPES = ("section", "subscription_url")
    # Exclusion lists live in a "bypass" section (the second section: 1st = connection, 2nd = bypass).
    BYPASS_ACTIONS = ("exclusion", "bypass")   # `action` values that mean "bypass the VPN"
    BYPASS_ACTION = "exclusion"                  # value written into a newly created bypass section
    NEW_SECTION = "section_2"                    # uci name of that section (uci names have no spaces)
    NEW_SECTION_LABEL = "Section 2"              # the name shown in LuCI

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings()
        self._last_status = "draft"

    @property
    def verified(self) -> bool:
        return self._last_status == "verified"

    def install_url(self, ref: str) -> str:
        return self.INSTALL.format(ref=ref or "main")

    # ---- templates ----------------------------------------------
    def template_path(self, kind: str):
        fname = f"forkop-{'subscription' if kind == 'subscription' else 'link'}.uci"
        user = self.settings.root / "templates" / fname
        return user if user.is_file() else DATA / "templates" / fname

    def template_text(self, kind: str) -> str:
        return self.template_path(kind).read_text(encoding="utf-8")

    def configure(self, spec: VpnSpec):
        text = self.template_text(spec.kind)
        self._last_status = U.template_status(text)
        sections = U.parse_uci(text)
        if not sections:
            raise StageError("The Forkop template is empty or unreadable", str(self.template_path(spec.kind)))
        if spec.exclusion_section:     # the router already has a bypass section: write the list there, no duplicate
            tpl_sec = self.domains_location()[0]
            for sec in sections:
                if sec.name == tpl_sec:
                    sec.name = spec.exclusion_section
        subs = {"@@SUBSCRIPTION@@": spec.subscription, "@@LINK@@": spec.link, "@@LAN_NET@@": spec.lan_net,
                "@@MODEL@@": spec.model or "OpenWrt router", "@@RELEASE@@": spec.release or "OpenWrt",
                "@@HWID@@": spec.hwid or "0000-0000-0000-0000",
                "@@SUBSCRIPTION_UPDATE_INTERVAL@@": self.settings.subscription_update_interval,
                "@@DOMAINS_LINES@@": "\n".join(spec.domains), "@@DOMAINS_SPACE@@": " ".join(spec.domains)}
        try:
            rendered = U.render(sections, subs, {"@@DOMAINS_LIST@@": spec.domains})
            body = U.to_script(self.package, rendered, merge=self.MERGE_SECTIONS)
        except ValueError as exc:
            raise StageError(f"Template error: {exc}", str(self.template_path(spec.kind)))
        cleanup = ""
        if spec.fresh:   # first setup: drop connection sections created by hand / by the installer
            exprs = " ".join(f"-e 's/^{self.package}\\.\\([^.=]*\\)={t}$/\\1/p'" for t in self.OWNED_TYPES)
            cleanup = (f"for s in $(uci show {self.package} 2>/dev/null | sed -n {exprs}); do "
                       f"uci -q delete {self.package}.$s; done\n")
        script = (PRELUDE + f'uci -q show {self.package} >/dev/null 2>&1 || {{ echo "NO_PACKAGE"; exit 4; }}\n'
                  + cleanup + body + f"uci commit {self.package}\n$R/etc/init.d/{self.package} enable >/dev/null 2>&1\necho VPN_COMMITTED\n")
        return script, U.expected_readback(self.package, rendered)

    def domains_location(self):
        """Find the section/option that carries the exclusion list in the active template."""
        kinds = sorted(("subscription", "link"), key=lambda k: self.template_path(k).parent == DATA / "templates")
        for kind in kinds:  # a user-supplied (calibrated) template wins over the draft one
            for s in U.parse_uci(self.template_text(kind)):
                for k, key, val in s.items:
                    if "@@DOMAINS_LINES@@" in val:
                        return s.name, key, "lines"
                    if "@@DOMAINS_SPACE@@" in val:
                        return s.name, key, "space"
                    if val == "@@DOMAINS_LIST@@":
                        return s.name, key, "list"
        raise StageError("The Forkop template has no domain-list placeholder")

    # ---- where the exclusion list lives on a router that is already set up -------------------
    def sections_script(self) -> str:
        sed = f"-e 's/^{self.package}\\.\\([^.=]*\\)=section$/\\1/p'"
        return (PRELUDE + "set -f\n"
                f"for s in $(uci -q show {self.package} 2>/dev/null | sed -n {sed}); do\n"
                f'  echo "SECTION $s|$(uci -q get {self.package}.$s.action)"\n'
                "done\n")

    def parse_sections(self, out: str) -> list:
        """-> [(name, action)] in config order."""
        res = []
        for line in out.splitlines():
            if line.startswith("SECTION "):
                name, _, action = line[8:].partition("|")
                res.append((name.strip(), action.strip()))
        return res

    def pick_exclusion_section(self, sections: list):
        """Connection + bypass already there -> the bypass one carries the exclusions.
        Only connection section(s) -> a new bypass section ('Section 2') has to be created."""
        for name, action in sections:
            if action in self.BYPASS_ACTIONS:
                return name, True
        taken = {n for n, _ in sections}
        name, i = self.NEW_SECTION, 2
        while name in taken:
            i += 1
            name = f"section_{i}"
        return name, False

    def create_section_script(self, name: str) -> str:
        ref = f"{self.package}.{name}"
        return (f"uci set {ref}='section'\n"
                f"uci set {ref}.label={sh_quote(self.NEW_SECTION_LABEL)}\n"
                f"uci set {ref}.enabled='1'\n"
                f"uci set {ref}.action={sh_quote(self.BYPASS_ACTION)}\n")

    def verify(self, kv: dict, expected: dict, spec: VpnSpec) -> list:
        return super().verify(kv, expected, spec)


# ---- calibration: turn a hand-configured router into a template ---------------------------
import re as _re

_LINK_RE = _re.compile(r"^(vless|vmess|trojan|ss|hysteria2|hy2|tuic)://", _re.I)
_DOMAIN_RE = _re.compile(r"^[a-z0-9_.-]+\.[a-z]{2,}$", _re.I)


def export_template(uci_text: str, kind: str, lan_net: str = "") -> str:
    """Make a template out of `uci export forkop` of a router configured by hand in LuCI:
    secrets and per-router values become placeholders. The result is a DRAFT until reviewed."""
    out = ["# status: draft", f"# generated by `routerforge probe --export-template {kind}` - REVIEW IT, then set status: verified",
           "# Sections not needed for a client setup (dashboards, tests, etc.) can be removed.", ""]
    for s in U.parse_uci(uci_text):
        if not s.name:
            continue                                   # templates use named sections only
        out.append(f"config {s.type} '{s.name}'")
        domains, lists = [], {}
        for k, key, val in s.items:
            v = val
            if k == "option" and _LINK_RE.match(val.strip()):
                v = "@@LINK@@"
            elif k == "option" and _re.match(r"^https?://", val.strip()) and kind == "subscription" and ("sub" in key or "url" in key):
                v = "@@SUBSCRIPTION@@"
            elif lan_net and val.strip() == lan_net:
                v = "@@LAN_NET@@"
            elif k == "option" and "\n" in val and sum(bool(_DOMAIN_RE.match(x.strip())) for x in val.splitlines()) >= 3:
                v = "@@DOMAINS_LINES@@"
            elif k == "option" and " " in val.strip() and sum(bool(_DOMAIN_RE.match(x)) for x in val.split()) >= 3:
                v = "@@DOMAINS_SPACE@@"
            elif k == "list" and _DOMAIN_RE.match(val.strip()):
                lists.setdefault(key, 0)
                lists[key] += 1
                if lists[key] > 1:
                    continue
                v = "@@DOMAINS_LIST@@"
            q = v.replace("'", "'\\''") if "\n" not in v else v
            out.append(f"\t{k} {key} '{q}'")
        out.append("")
    return "\n".join(out)
