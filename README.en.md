# AG-216 Server

A lightweight, no-root home server toolkit for ARM Android TV boxes using
Termux and a private Tailscale network. Designed for the Aceline AG-216
(Android 10, 2 GB RAM, 16 GB storage); other compatible ARM devices need
their own validation.

**Status:** early public release. The project's Linux tests use temporary
synthetic data and mock Android package/service commands where appropriate.
This does not certify every vendor firmware or guarantee 24/7 availability.

## Features

- Native OpenSSH on TCP 8022, bound to a single Tailscale IPv4 address.
- Ed25519 host and client keys, password-to-key-only transition, supervised
  service and Termux:Boot restart support.
- Optional Debian via PRoot-Distro; Python and Git in native Termux.
- Encrypted GnuPG backups; a browser dashboard for metrics, connectivity
  history, notes and downloading completed encrypted archives.
- Optional owner-paired Telegram status bot, and Wake-on-LAN for compatible
  network adapters. Wake-on-Wi-Fi is not guaranteed.

## Getting started

Install official Termux and Termux:Boot from the same trusted source (F-Droid
or official GitHub builds appropriate to your Android version), and install
Tailscale. Open Termux:Boot once. Connect the box and your clients to your
private tailnet and restrict access to the box in its access policy.

Copy the source directory to your private Termux home, then run:

```bash
cd ~/ag216-server
bash install.sh --tailscale-ip YOUR_BOX_TAILSCALE_IPV4
passwd
bash ~/.local/share/ag216-server/start.sh
bash ~/.local/share/ag216-server/status.sh
```

Compare the SSH host key fingerprint on the box before your first connection.
Generate a separate Ed25519 key per client; copy **only** the public key to the
box and add it using `install.sh --add-key /path/to/key.pub`. After a successful
key login, run `install.sh --key-only`; keep a local Termux session open until a
fresh client login works. Test access over mobile data and after a cold boot.

To build the dashboard, from the project directory on a computer:

```bash
python3 tools/build_release.py
```

Copy `dist/ag216-dashboard.pyz` to the box through your SSH connection and run
`python ~/ag216-dashboard.pyz setup` with the file placed in your home directory.
Restrict TCP 8080 in the Tailscale policy to the same trusted clients. Store the
generated password locally. Never expose the dashboard or SSH to the public
Internet.

The [Russian setup guide](ИНСТРУКЦИЯ.md) contains exact client and recovery
steps. See [README.md](README.md), [tests](tests/README.md), [security](SECURITY.md)
and [contributing](CONTRIBUTING.md). Third-party software is installed from its
own official distribution sources and is not included in this repository.
