# Android TV Server

A lightweight home server toolkit for compatible Android TV boxes from
different manufacturers. It uses Termux and a private Tailscale network
without root, firmware flashing, or public ports.

[Русский](README.md) · [Device report](.github/ISSUE_TEMPLATE/device-compatibility.md)

## Compatibility matrix

| Component | Requirement or trade-off |
| --- | --- |
| Android | Android 8.0 (API 26) or later. Use compatible official Termux, Termux:Boot, and Tailscale builds. |
| Native Termux ABI | `arm` (32-bit ARM), `aarch64` (64-bit ARM), `i686` (32-bit x86), or `x86_64` (64-bit x86). The installer reads `dpkg --print-architecture` in Termux. |
| Storage | At least 1 GiB free in the Termux volume for a fresh base install. At least 2 GiB free when adding Debian. |
| RAM | 2 GB total RAM recommended. A lower total produces a warning. Available RAM is reported when firmware exposes `MemAvailable`. |
| Network | Wi-Fi or Ethernet for the box. Remote clients reach it over Tailscale. Wake-on-LAN depends on the target adapter. |
| Debian | Optional. PRoot-Distro 5 pulls the native `debian:bookworm` image. Version 4 uses its built-in Debian recipe. |

The Aceline AG-216 (Android 10, Termux `arm`) was the starting configuration.
The v0.2 API and ABI tests use fixture data. Verify inbound Tailscale access,
cold boot, standby and network recovery on each actual firmware before
relying on it for unattended service. Vendor sleep and process limits vary.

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
bash install.sh --check
bash install.sh --tailscale-ip YOUR_BOX_TAILSCALE_IPV4
passwd
bash ~/.local/share/ag216-server/start.sh
bash ~/.local/share/ag216-server/status.sh
```

The check is read-only and offline. Use `bash install.sh --check --debian`
before adding Debian. An unsupported API or ABI, or insufficient storage,
returns a nonzero exit status. Low RAM is a warning.

Compare the SSH host key fingerprint on the box before your first connection.
Generate a separate Ed25519 key per client; copy **only** the public key to the
box and add it using `install.sh --add-key /path/to/key.pub`. After a successful
key login, run `install.sh --key-only`; keep a local Termux session open until a
fresh client login works. Test access over mobile data and after a cold boot.

To build the dashboard, from the project directory on a computer:

```bash
python3 tools/build_release.py
```

This writes `dist/Android-TV-Server-source.zip` and `dist/ag216-dashboard.pyz`.
Copy `dist/ag216-dashboard.pyz` to the box through your SSH connection and run
`python ~/ag216-dashboard.pyz setup` with the file placed in your home directory.
Restrict TCP 8080 in the Tailscale policy to the same trusted clients. Store the
generated password locally. Never expose the dashboard or SSH to the public
Internet.

If the firmware offers Always-on VPN, enable it for Tailscale and test a
cold boot. Otherwise, `setup-tailscale-boot.sh` provides a best-effort
Termux:Boot hook. After a network outage, wait for Tailscale to reconnect and
open a new client session. See the [device checklist](ПРОВЕРКИ.md).

## Upgrading an existing installation

Keep the installed Termux apps and their data. From the new source directory,
run `bash install.sh --tailscale-ip CURRENT_BOX_TAILSCALE_IPV4` using the box's
current address. The `ag216-*` paths, host key, authorized keys, SSH password
mode, and stopped state are preserved. Verify a fresh SSH login.

Run `backup.sh settings` before updating. For the dashboard, transfer the new
zipapp and run its `setup` command. It starts the updated dashboard with the
existing password, notes, and configuration. If the browser prompts again,
use the existing password. For an already paired bot, stop the old copy,
replace the script in `~/.local/share/ag216-telegram/` with mode `600`, and
start it when needed. Leave its state directory in place to keep the pairing.

The [Russian setup guide](ИНСТРУКЦИЯ.md) contains exact client and recovery
steps. See [README.md](README.md), [tests](tests/README.md), [security](SECURITY.md)
and [contributing](CONTRIBUTING.md). Third-party software is installed from its
own official distribution sources and is not included in this repository.
