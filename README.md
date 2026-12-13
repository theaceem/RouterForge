# RouterForge

**Turn a router into a VPN router in one click** - flash OpenWrt, install [Forkop](https://github.com/ushan0v/forkop)
(or Podkop), set up Wi-Fi, and prove it works. With verified backups, one-click rollback and a maintenance mode for
routers you have already set up.

> 🇷🇺 [Описание на русском](README.ru.md)

## What it does
- **Flash → configure → verify** a router in a single run: model detection, OpenWrt image from the official
  catalog (SHA-256 verified), LAN/time/Wi-Fi, VPN backend, final end-to-end check (the PC's exit IP must change).
- **Works with any modern OpenWrt-capable router** (generic mode with capability checks: OpenWrt 24.10+, RAM, flash).
  Tested models get a *verified* profile with pinned hashes and stock-firmware notes.
- **Snapshots & rollback** - a verified snapshot before every change; roll back only the VPN config, or the whole
  router. Failed changes roll back automatically.
- **Maintenance mode** - change subscription/server, edit exclusion lists, change Wi-Fi, update the VPN component,
  migrate Podkop → Forkop. No need to re-run the full setup.
- **Server choice** - automatic (the router picks the fastest) or pick one server from a subscription.
- **Language, country (Wi-Fi regdomain), timezone** are settings, not hard-coded. Exclusion lists per country/preset.
- **For client work** - per-client report and journal (CSV), encrypted secrets file, printable one-page PDF with a
  Wi-Fi QR code.
- **Modern GUI** (PySide6, dark/light) + full **CLI** + a built-in **demo router** to try everything without hardware.

## Quick start
1. Download `RouterForge.exe` from [Releases](../../releases) and run it (no Python needed), **or**
   `pip install -e .[gui,secure,pdf]` and run `routerforge`.
2. Connect your PC to a LAN port of the router; put internet into its WAN port.
3. Paste the subscription/link, choose the Wi-Fi name and password, press **Start**.

Try it without a router: `routerforge --demo setup --source "vless://…" --ssid Demo --wifi-password 12345678 --yes`

```
routerforge setup | status | snapshots | rollback | vpn | exclusions | wifi | update | migrate
routerforge models <query> | firmware <board> | probe | settings | countries | timezones
```

## Supported devices
| Device | Status |
|---|---|
| Xiaomi AX3000T (OpenWrt 25.x) | **verified** (original RouterForge target) |
| Xiaomi AX3000T *ubootmod* | refused on purpose |
| any other OpenWrt router | generic mode - allowed if it passes the capability checks |

Flashing **from stock firmware** is model specific and is not automated in general: RouterForge detects stock,
shows the model's instructions and continues automatically once OpenWrt is running. See
[docs/ADD_A_DEVICE.md](docs/ADD_A_DEVICE.md).

## Honest status (v2.0.0-alpha.4)
| Part | State |
|---|---|
| Core, snapshots, rollback, maintenance, firmware catalog | implemented, **70 automated tests on a router emulator** that runs the real shell scripts |
| Podkop backend | uses the schema of the original, hardware-proven RouterForge |
| **Forkop backend** | template driven; the connection part follows a real Forkop 2.0 config; exclusions and single-link mode are still **drafts** - calibrate them once on a real router: [docs/FORKOP_CALIBRATION.md](docs/FORKOP_CALIBRATION.md) |
| GUI | written against PySide6; has a headless smoke test in CI, **headless GUI smoke test passes in CI; real desktop validation still pending** |
| `.exe` build | spec + release workflow included, **Windows release build is automated** |
| Real hardware | not yet re-tested with v2 - run your first setup on a spare router and read the report |

## Safety
- Nothing is changed before a snapshot is taken and verified (SHA-256, router vs PC).
- Images are flashed only after SHA-256 verification and the router's own `sysupgrade -T`.
- Everything the router executes is a visible shell script; no data leaves your PC except requests to
  `downloads.openwrt.org`, GitHub (installer, fetched by the router), your subscription URL and `api.ipify.org`.
- SSH host keys are not verified (direct cable to a freshly flashed router, whose key changes every flash).
- `RouterForge/` (reports, snapshots, secrets) contains VPN links and passwords - never commit or share it.
  See [SECURITY.md](SECURITY.md).

## Development
`python -m unittest discover -s tests` · architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) ·
building: [docs/BUILDING.md](docs/BUILDING.md)

## Disclaimer
Selling VPN services or VPN-configured devices may be regulated where you live; checking that is your responsibility.
Flashing firmware can brick a device. Provided as-is under the MIT license.
