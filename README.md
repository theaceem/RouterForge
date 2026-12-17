# RouterForge

**Turn a router into a VPN router in one click** - flash OpenWrt, install [Forkop](https://github.com/ushan0v/forkop)
(or Podkop), set up Wi-Fi, and prove it works. With verified backups, one-click rollback and a maintenance mode for
routers you have already set up.

> 🇷🇺 [Описание на русском](README.ru.md)

## Interface screenshots

RouterForge 2.0.2 in demo mode.

![Home — RouterForge](docs/screenshots/2.0.2/en/home.png)

<details>
<summary>More screens</summary>

### Setup

![Setup — RouterForge](docs/screenshots/2.0.2/en/setup.png)

### Maintenance

![Maintenance — RouterForge](docs/screenshots/2.0.2/en/maintenance.png)

### Diagnostics

![Diagnostics — RouterForge](docs/screenshots/2.0.2/en/diagnostics.png)

### Snapshots

![Snapshots — RouterForge](docs/screenshots/2.0.2/en/snapshots.png)

### Settings

![Settings — RouterForge](docs/screenshots/2.0.2/en/settings.png)

</details>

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

[2.0.1 release notes (Russian)](docs/releases/v2.0.1.md)

## Quick start
1. Download `RouterForge-Setup.exe` (installer) or `RouterForge.exe` (standalone) from [Releases](../../releases), **or**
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

## What's new in 2.0.2

- Change the subscription or edit the exclusion list directly from Home.
- Sharper Windows icons for the desktop, Start menu and taskbar.
- [2.0.2 release notes (Russian)](docs/releases/v2.0.2.md)

## What's new in 2.0.1
- Forkop server picker: search, per-router/group favorites, 50-server pages, and active-server display.
- Background latency checks for the current page (up to four concurrent requests), with optional latency sorting.
- Remote HTTP provider refresh via Clash API, including partial-failure reporting.
- Verified server selection and best-effort restoration of the previous selection on failure.
- Windows installer and application version aligned to 2.0.1. Branch builds are CI artifacts; version tags publish releases.

Latency checks use an HTTPS request to Google's generate_204 endpoint through the selected proxy. They are not ICMP ping.
The new Forkop operations require a compatible Clash API and still need validation on real hardware.

## Implementation and validation status (2.0.1)
| Part | State |
|---|---|
| Core, snapshots, rollback, maintenance, firmware catalog | implemented, automated tests including a router emulator that runs the real shell scripts |
| Podkop backend | uses the schema of the original, hardware-proven RouterForge |
| **Forkop backend** | template driven; the connection part follows a real Forkop 2.0 config; exclusions and single-link mode are still **drafts** - calibrate them once on a real router: [docs/FORKOP_CALIBRATION.md](docs/FORKOP_CALIBRATION.md) |
| GUI | written against PySide6; has a headless smoke test in CI, **headless GUI smoke test passes in CI; real desktop validation still pending** |
| `.exe` build | spec + release workflow included, **Windows release build is automated** |
| Real hardware | not yet re-tested with v2 - run your first setup on a spare router and read the report |

## Safety
- Configuration changes use verified snapshots (SHA-256, router vs PC). Runtime server selection instead restores the previous selection on failure; subscription refresh does not restore downloaded provider data.
- Images are flashed only after SHA-256 verification and the router's own `sysupgrade -T`.
- Everything the router executes is a visible shell script; no data leaves your PC except requests to
  `downloads.openwrt.org`, GitHub (installer, fetched by the router), your subscription URL, `api.ipify.org`, and the latency-test endpoint described above.
- SSH host keys are not verified (direct cable to a freshly flashed router, whose key changes every flash).
- `RouterForge/` (reports, snapshots, secrets) contains VPN links and passwords - never commit or share it.
  See [SECURITY.md](SECURITY.md).

## Development
`python -m unittest discover -s tests` · architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) ·
building: [docs/BUILDING.md](docs/BUILDING.md)

## Disclaimer
Selling VPN services or VPN-configured devices may be regulated where you live; checking that is your responsibility.
Flashing firmware can brick a device. Provided as-is under the MIT license.

### Pause a Forkop routing section

Connect to your router and open **Home → Routing sections** (also available under
**Maintenance**). Pause a section for one hour, five hours, or until manually
resumed. **Resume now** ends a pause early. The router owns the timer, so the
desktop app can be closed. If the router was off when the timer expired, the
router retries after boot once its clock catches up. Restarting Forkop to apply
a change can briefly interrupt connections.
