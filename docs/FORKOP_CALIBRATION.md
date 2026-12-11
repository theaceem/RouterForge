# Calibrating the Forkop template (do this once)

**Status.** The subscription template's *connection* part (`settings` / `section` / `subscription_url`, incl. the
device headers and HWID) now follows a real Forkop 2.0.0 config exported from a router. Still unverified, because
no real example has been seen yet: the **exclusion section** (`rf_direct`: `action`, `destinations`) and the
**single-link** connection (`forkop-link.uci`). To close them, configure those two things by hand in LuCI on a
test router and send `routerforge probe` (secrets are redacted automatically).

RouterForge does not hard-code Forkop's option names. The VPN setup is a text **template** in `uci export`
format (`src/routerforge/data/templates/forkop-*.uci`) with placeholders (`@@SUBSCRIPTION@@`, `@@LINK@@`,
`@@LAN_NET@@`, `@@DOMAINS_LINES@@`, `@@DOMAINS_SPACE@@`, `@@DOMAINS_LIST@@`).

The two templates that ship with the repo are marked `# status: draft`: their option names are a best guess and
**have not been verified on a router running Forkop**. While a template is a draft, RouterForge still works but
adds a warning to the report, and the final verification (service running, config read back, PC exit IP changed)
decides whether the run succeeded. A failed run is rolled back automatically.

## How to produce a verified template
1. On a test router, install Forkop and configure it **by hand in LuCI**: add your subscription (or one server
   link), the "whole LAN through the VPN" rule, and a small exclusion list.
2. Run:
   ```
   routerforge probe --export-template subscription > forkop-subscription.uci
   routerforge probe --export-template link         > forkop-link.uci
   ```
   Secrets and per-router values are replaced by placeholders automatically.
3. Read the result, delete sections you do not want to manage, check that the placeholders sit where they belong.
4. Change `# status: draft` to `# status: verified` and put the files in `<data dir>/templates/`
   (they override the built-in ones). Run a full setup on a clean router; if the report says
   "PC exits via the VPN server" - the template is good. Then send it as a pull request.

`routerforge probe` (without `--export-template`) prints the router's config with secrets redacted - safe to paste
into an issue.

## Rules for templates
- Named sections only (`config section 'main'`), never anonymous ones.
- Every named section of the template is deleted and recreated on apply; other sections are left alone.
- One option must carry the exclusion list through a `@@DOMAINS_*@@` placeholder - that is how maintenance mode
  edits exclusions later.
