# Security

- **Secrets**: reports, snapshots and `secrets.txt`/`secrets.enc` contain VPN links, Wi-Fi and root passwords.
  They live in `<data dir>` (default `~/RouterForge`), are created with owner-only permissions where the OS supports
  it, and must never be committed (`.gitignore` covers them). Turn on *Encrypt secrets* (scrypt + Fernet) when you
  carry a laptop between clients.
- **Network**: the PC contacts only downloads.openwrt.org, your subscription URL and api.ipify.org. The router itself
  contacts GitHub to fetch the VPN installer. Pin `install_ref` to a tag for reproducible installs.
- **SSH host keys are not verified**: setup runs over a direct cable to a router that was just flashed. Do not use
  RouterForge over an untrusted network.
- **Report a vulnerability**: open a private security advisory on the repository.
