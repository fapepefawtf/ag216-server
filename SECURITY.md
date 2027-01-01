# Security

This project is intended only for devices and private networks that you own or
administer. It is not a public hosting stack. The dashboard authenticates with
HTTP Basic over the encrypted Tailscale tunnel; do not expose it directly to
the Internet, use Tailscale Funnel, or forward ports from your router.

- Keep Android, Termux and Tailscale updated. Vendor firmware may no longer
  receive security patches. Do not treat this device as a high-trust vault.
- Limit Tailscale grants to your own authorized client devices; enable
  multi-factor authentication on your identity provider. Verify the server
  host fingerprint before connecting. Switch SSH to key-only after confirming
  access using your key; keep physical access for recovery.
- Telegram is optional. Only the paired account may ask the bot for status.
  Telegram receives that status through its Bot API; it is not end-to-end
  encrypted. Do not send sensitive content over the bot.
- Never commit a private SSH key, real tailnet policy, token, password, log,
  config, IP or MAC address, or backup. A backup may contain application secrets.
  Use only generated test data in issues.
- The internet monitor makes periodic HEAD requests to example.com and Google's
  connectivity-check endpoint. It measures reachability, not VPN connectivity.
- Report security issues through GitHub private vulnerability reporting if
  enabled. If unavailable, open a minimal issue asking for a private channel;
  do not include exploit payloads or personal data in a public issue.

See the Russian setup and validation guides for a cold boot, standby and
off-network access checklist.
