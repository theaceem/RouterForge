# Architecture

```
cli.py / gui/app.py            thin front-ends
        |
scenario.Job  (setup)          maintenance.Session (change an existing router)
        |                              |
        +--> devices   model detection, profiles, capability checks
        +--> firmware  OpenWrt catalog + verified download      flasher  sysupgrade over SSH
        +--> snapshots verified backups, config / full rollback
        +--> backends  Forkop (template driven) / Podkop (legacy)  + uci_template engine
        +--> wifi, exclusions, links, settings, i18n, secrets_store, report, handout
        |
transport.py (paramiko)   or   emulator.py (real shell scripts on a fake OpenWrt root)
```

**Everything the router runs is a shell script** built by the core and executed through `tr.run(script)`.
That is what makes the emulator honest: tests execute the very same scripts on a local `sh`, with small shims for
`uci`, `sysupgrade`, `apk`, `wget`, `passwd`, `wifi`. It already caught real bugs (sourcing a missing file kills a
POSIX `sh`; installer re-runs wiping config).

Safety rules baked into the flow:
1. Nothing is changed before a snapshot is taken **and verified** by SHA-256 (router vs PC).
2. An image is flashed only if its SHA-256 matches (pinned hash, else the one published by OpenWrt) and the router's
   own `sysupgrade -T` accepts it.
3. Every change in maintenance mode is wrapped in "snapshot -> change -> verify -> roll back on failure".
4. "Done" requires: service running, config read back identical, Wi-Fi/timezone/LAN as requested, and the PC's
   external IP actually changed (or equals the server's IP in single-server mode).
5. A snapshot of router A cannot be restored onto router B.
