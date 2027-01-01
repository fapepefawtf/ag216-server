"""Проверка connect.ps1 в PowerShell на Linux с подставным ssh.exe."""

import os
import shutil
import subprocess
import tempfile
import unittest
from ipaddress import IPv4Network
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PWSH = os.environ.get("AG216_PWSH") or shutil.which("pwsh")
VPN_IP = str(IPv4Network("100.64.0.0/10").network_address + 21)


@unittest.skipUnless(PWSH and os.name == "posix", "нужен PowerShell (pwsh) на Unix")
class ConnectTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="ag216-powershell-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.key = self.root / "fixture-identity"
        self.key.touch()
        self.log = self.root / "fixture-ssh-args"
        fake = self.root / "ssh.exe"
        fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$FIXTURE_RESULT"\nexit 19\n')
        fake.chmod(0o700)
        self.env = os.environ.copy()
        self.env.update(PATH=f"{self.root}{os.pathsep}{os.defpath}", FIXTURE_RESULT=str(self.log),
                        XDG_CACHE_HOME=str(self.root / "cache"), XDG_CONFIG_HOME=str(self.root / "cfg"),
                        XDG_DATA_HOME=str(self.root / "data"), POWERSHELL_TELEMETRY_OPTOUT="1")

    def connect(self, address, key, *args):
        return subprocess.run(
            [PWSH, "-NoLogo", "-NoProfile", "-File", str(ROOT / "connect.ps1"),
             "-Server", address, "-User", "fixture_user", "-IdentityFile", str(key), *args],
            env=self.env, capture_output=True, timeout=15,
        )

    def test_ssh_arguments_and_exit_status(self):
        proc = self.connect(VPN_IP, self.key, "-LocalWebPort", "8080")
        self.assertEqual(proc.returncode, 19, proc.stderr)
        args = self.log.read_text().splitlines()
        self.assertIn("PreferredAuthentications=publickey", args)
        self.assertIn("StrictHostKeyChecking=ask", args)
        self.assertIn("127.0.0.1:8080:127.0.0.1:8000", args)
        self.assertIn(f"fixture_user@{VPN_IP}", args)

    def test_invalid_ipv4_and_public_key_are_rejected(self):
        ip = VPN_IP.rsplit(".", 1)[0] + ".999"
        self.assertNotEqual(self.connect(ip, self.key).returncode, 0)
        public = self.key.with_suffix(".pub")
        public.touch()
        self.assertNotEqual(self.connect(VPN_IP, public).returncode, 0)
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()
