# Adding a device

Any OpenWrt router that passes the capability checks (OpenWrt 24.10+, ~128 MB RAM, ~18 MB free flash) already works
in **generic** mode. A profile in `src/routerforge/data/devices/<key>.json` upgrades a model to **verified** and can add:

```json
{
  "key": "my-router",
  "title": "Vendor Model",
  "boards": ["vendor,model"],            // board_name reported by the router
  "status": "verified",                   // verified | experimental | unsupported
  "note": "anything worth knowing",
  "factory_partitions": ["Factory"],      // calibration partitions that MUST be backed up before flashing
  "require_factory_backup_on_flash": true,
  "stock": { "recipe": "...", "instructions": { "en": "...", "ru": "..." } },
  "pins": { "25.12.6": { "<image file name>": "<sha256>" } }
}
```

Mark a model `verified` only after a full run on real hardware: flash, setup, reboot, rollback.
`unsupported` + `refuse_reason` blocks a variant that must not be flashed with the generic image.

## Flashing from stock firmware
Every vendor does this differently, so it is not automated in general. What RouterForge does today:
it detects stock firmware and shows the model-specific instructions from the profile. After you reach OpenWrt
(for the AX3000T: XMiR-Patcher -> initramfs), RouterForge takes over and flashes the permanent image.
Automating a model's stock procedure (web upload, TFTP, SSH exploit) means adding a recipe for it - only after
it has been tested on that hardware.
