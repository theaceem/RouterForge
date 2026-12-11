"""Podkop backend (https://github.com/itdoginfo/podkop) - the schema the original RouterForge used."""
from __future__ import annotations

from ..devices import PRELUDE
from ..errors import StageError
from ..util import sh_quote
from .base import Backend, VpnSpec


class PodkopBackend(Backend):
    name = "podkop"
    package = "podkop"
    verified = True
    INSTALL = "https://raw.githubusercontent.com/itdoginfo/podkop/refs/heads/{ref}/install.sh"

    def __init__(self, settings=None):
        self.settings = settings

    def install_url(self, ref: str) -> str:
        return self.INSTALL.format(ref=ref or "main")

    def configure(self, spec: VpnSpec):
        if not spec.link:
            raise StageError("Podkop needs a single server link (pick a server from the subscription)")
        text = "\n".join(spec.domains)
        script = PRELUDE + f'''
uci -q get podkop.main >/dev/null || {{ echo "NO_MAIN"; exit 4; }}
uci set podkop.main.connection_type='proxy'
uci set podkop.main.proxy_config_type='url'
uci set podkop.main.proxy_string={sh_quote(spec.link)}
uci -q delete podkop.main.fully_routed_ips
uci add_list podkop.main.fully_routed_ips={sh_quote(spec.lan_net)}
uci -q delete podkop.direct
uci set podkop.direct='section'
uci set podkop.direct.connection_type='exclusion'
uci set podkop.direct.user_domain_list_type='text'
uci set podkop.direct.user_domains_text={sh_quote(text)}
uci commit podkop
$R/etc/init.d/podkop enable >/dev/null 2>&1
echo VPN_COMMITTED
'''
        expected = {"main.connection_type": "proxy", "main.proxy_config_type": "url",
                    "main.proxy_string": spec.link, "main.fully_routed_ips": spec.lan_net,
                    "direct.connection_type": "exclusion", "direct.user_domain_list_type": "text",
                    "direct.user_domains_text": text}
        return script, expected

    def domains_location(self):
        return "direct", "user_domains_text", "lines"
