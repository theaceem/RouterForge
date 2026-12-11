"""Wi-Fi configuration script (all radios, one SSID, WPA2, country code)."""
from .devices import PRELUDE
from .util import sh_quote

_TEMPLATE = r'''
RADIOS=$(uci show wireless 2>/dev/null | sed -n 's/^wireless\.\([^.=]*\)=wifi-device$/\1/p')
[ -n "$RADIOS" ] || { echo NO_RADIO; exit 5; }
for r in $RADIOS; do
  uci set "wireless.$r.country"=@@CC@@
  uci set "wireless.$r.disabled=0"
  found=0
  for i in $(uci show wireless | sed -n 's/^wireless\.\([^.=]*\)=wifi-iface$/\1/p'); do
    [ "$(uci -q get "wireless.$i.device")" = "$r" ] || continue
    found=1
    uci set "wireless.$i.mode=ap"; uci set "wireless.$i.network=lan"
    uci set "wireless.$i.ssid"=@@SSID@@
    uci set "wireless.$i.encryption=psk2"
    uci set "wireless.$i.key"=@@KEY@@
    uci set "wireless.$i.disabled=0"
  done
  if [ "$found" = 0 ]; then
    n=$(uci add wireless wifi-iface)
    uci set "wireless.$n.device=$r"; uci set "wireless.$n.mode=ap"; uci set "wireless.$n.network=lan"
    uci set "wireless.$n.ssid"=@@SSID@@; uci set "wireless.$n.encryption=psk2"; uci set "wireless.$n.key"=@@KEY@@
  fi
done
uci commit wireless
echo "WIFI_COMMITTED=$(echo "$RADIOS" | wc -w)"
'''


def wifi_script(cc: str, ssid: str, password: str) -> str:
    return PRELUDE + (_TEMPLATE.replace("@@CC@@", sh_quote(cc)).replace("@@SSID@@", sh_quote(ssid))
                      .replace("@@KEY@@", sh_quote(password)))
