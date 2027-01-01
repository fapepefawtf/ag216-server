"""Проверка скриптов с временным HOME и подставными командами Android."""

import os
import secrets
import shlex
import shutil
import stat
import subprocess
import tempfile
import unittest
from ipaddress import IPv4Network
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Синтетический адрес внутри нужного диапазона. Сетевых обращений по нему нет.
VPN_IP = str(IPv4Network("100.64.0.0/10").network_address + 17)


class TermuxScripts(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="ag216-test-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.home = self.root / "home"
        self.prefix = self.root / "prefix"
        self.bin = self.prefix / "bin"
        self.source = self.root / "scripts"
        self.home.mkdir(mode=0o700)
        self.bin.mkdir(parents=True)
        self.source.mkdir()
        self.cfg = self.home / ".config/ag216-server"
        self.state = self.home / ".local/state/ag216-server"
        self.app = self.home / ".local/share/ag216-server"
        self.service = self.state / "service"
        self.boot = self.home / ".termux/boot"
        self.keys = self.cfg / "authorized_keys"
        self.env = os.environ.copy()
        for name in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY"):
            self.env.pop(name, None)
        self.env.update(HOME=str(self.home), PREFIX=str(self.prefix), LC_ALL="C",
                        PATH=f"{self.bin}{os.pathsep}{os.defpath}")
        for path in ROOT.glob("*.sh"):
            content = path.read_text().replace("/system/bin/getprop", "getprop")
            content = content.replace("/proc/meminfo", shlex.quote(str(self.root / "meminfo")))
            if path.name == "common.sh":
                content += "\nrequire_termux() { :; }\n"
            (self.source / path.name).write_text(content)
        (self.root / "meminfo").write_text("MemTotal: 2600000 kB\nMemAvailable: 1050000 kB\n")
        for command in ("sh", "bash", "sleep"):
            (self.bin / command).symlink_to(shutil.which(command))
        self.command("getprop", 'test "$1" = ro.build.version.sdk && printf "%s\\n" "${FIXTURE_API-29}"')
        self.command("df", '''
            test "$*" = "-Pk -- $HOME"
            printf 'Filesystem 1024-blocks Used Available Capacity Mounted on\n'
            printf 'fixture 8000000 1000 %s 1%% /data\n' "${FIXTURE_SPACE-4000000}"
        ''')
        self.command("pkg", 'printf "%s\\n" "$*" >> "$HOME/mock-packages"')
        self.command("dpkg", '''
            if [ "$1" = --print-architecture ]; then printf '%s\\n' "${FIXTURE_ABI-arm}"; exit; fi
            exec /usr/bin/dpkg "$@"
        ''')
        self.command("dpkg-query", '''
            case "$*" in *proot-distro*) echo 5.12.0;; *) printf 'bash\t5.0\\n';; esac
        ''')
        self.command("sshd", 'test "$1" = -t && test -s "$3"')
        self.command("sv", '''
            case "$1" in
                status) test -e "$HOME/mock-supervisor" ;;
                *) printf "%s\\n" "$*" >> "$HOME/mock-supervisor-calls" ;;
            esac
        ''')
        self.command("termux-wake-lock", 'touch "$HOME/mock-wake"')
        self.command("termux-wake-unlock", 'rm -f -- "$HOME/mock-wake"')

    def command(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/sh\nset -eu\n" + body.strip() + "\n")
        path.chmod(0o700)

    def invoke(self, script, *args, ok=True, stdin=None):
        p = subprocess.run(["bash", str(self.source / script), *map(str, args)], env=self.env,
                           cwd=self.root, input=stdin, text=True, capture_output=True, timeout=30)
        self.assertEqual(p.returncode == 0, ok, p.stdout + p.stderr)
        return p

    def initialize(self):
        self.invoke("install.sh", "--tailscale-ip", VPN_IP)

    def public_key(self, name="fixture-client"):
        key = self.root / name
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "fixture", "-f", str(key)],
                       env=self.env, check=True, capture_output=True, timeout=10)
        return key.with_suffix(".pub")

    def test_shell_syntax(self):
        for path in ROOT.glob("*.sh"):
            with self.subTest(script=path.name):
                subprocess.run(["bash", "-n", str(path)], check=True, capture_output=True)

    def test_check_and_install_on_each_supported_abi(self):
        self.env.update(FIXTURE_API="26", FIXTURE_SPACE="1048576")
        for abi in ("arm", "aarch64", "i686", "x86_64"):
            with self.subTest(abi=abi):
                self.env["FIXTURE_ABI"] = abi
                before = set(self.home.rglob("*"))
                report = self.invoke("install.sh", "--check")
                self.assertIn("Android API: 26", report.stdout)
                self.assertIn(f"ABI Termux: {abi}\n", report.stdout)
                self.assertIn("Доступная RAM: 1050000 КиБ.", report.stdout)
                self.assertEqual(set(self.home.rglob("*")), before)
                self.initialize()

    def test_check_and_install_reject_old_android(self):
        self.env["FIXTURE_API"] = "25"
        for args in (("--check",), ("--tailscale-ip", VPN_IP)):
            result = self.invoke("install.sh", *args, ok=False)
            self.assertIn("Android 8 (API 26)", result.stderr)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_check_and_install_reject_unknown_platform(self):
        for variables in ({"FIXTURE_API": ""}, {"FIXTURE_ABI": "arm64-v8a"}):
            with self.subTest(variables=variables):
                self.env.update(variables)
                for args in (("--check",), ("--tailscale-ip", VPN_IP)):
                    self.invoke("install.sh", *args, ok=False)
                for key in variables:
                    self.env.pop(key)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_check_and_install_reject_low_or_unknown_space(self):
        for free in ("1048575", "unknown"):
            with self.subTest(free=free):
                self.env["FIXTURE_SPACE"] = free
                for args in (("--check",), ("--tailscale-ip", VPN_IP)):
                    report = self.invoke("install.sh", *args, ok=False)
                    self.assertIn("минимум 1 ГиБ" if free.isdecimal() else "Не удалось определить",
                                  report.stderr)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_debian_check_and_install_enforce_two_gib(self):
        self.env["FIXTURE_SPACE"] = "2097151"
        self.invoke("install.sh", "--check")
        report = self.invoke("install.sh", "--check", "--debian", ok=False)
        self.assertIn("минимум 2 ГиБ", report.stderr)
        self.assertEqual(list(self.home.iterdir()), [])
        self.initialize()
        packages = (self.home / "mock-packages").read_bytes()
        report = self.invoke("setup-debian.sh", ok=False)
        self.assertIn("минимум 2 ГиБ", report.stderr)
        self.assertEqual((self.home / "mock-packages").read_bytes(), packages)
        self.env["FIXTURE_SPACE"] = "2097152"
        self.invoke("install.sh", "--check", "--debian")

    def test_check_warns_on_low_ram_and_tolerates_missing_meminfo(self):
        memory = self.root / "meminfo"
        memory.write_text("MemTotal: 960000 kB\nMemAvailable: 0 kB\n")
        self.env["FIXTURE_SPACE"] = "2097152"
        for args in (("--check",), ("--check", "--debian")):
            result = self.invoke("install.sh", *args)
            self.assertIn("рекомендуется не менее 2 ГБ RAM", result.stderr)
            self.assertIn("Доступная RAM: 0 КиБ.", result.stdout)
        memory.write_text("MemTotal: 2600000 kB\n")
        self.assertIn("не предоставила MemAvailable", self.invoke("install.sh", "--check").stdout)
        memory.unlink()
        self.assertIn("не предоставила данные", self.invoke("install.sh", "--check").stdout)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_upgrade_preserves_keys_settings_and_app_data(self):
        self.initialize()
        self.invoke("install.sh", "--add-key", self.public_key())
        dashboard = self.home / ".local/state/ag216-dashboard"
        dashboard.mkdir()
        notes = dashboard / "dashboard.sqlite3"
        notes.write_bytes(b"fixture database")
        dashboard_config = dashboard / "config.json"
        dashboard_config.write_text("{}\n")
        application = self.home / "ag216-apps" / "fixture.txt"
        application.write_text("fixture data\n")
        host_key = self.cfg / "ssh_host_ed25519_key"
        ssh_config = self.cfg / "sshd_config"
        paths = (self.keys, host_key, host_key.with_suffix(".pub"), ssh_config, notes, dashboard_config, application)
        previous = {path: path.read_bytes() for path in paths}
        # A reinstall from extracted sources refreshes scripts without requiring 1 GiB again.
        self.env["FIXTURE_SPACE"] = "1000000"
        old_script = self.app / "status.sh"
        old_script.write_text("# Old version\n")
        package_log = (self.home / "mock-packages").read_bytes()
        self.initialize()
        self.assertEqual({path: path.read_bytes() for path in paths}, previous)
        self.assertEqual(old_script.read_bytes(), (self.source / "status.sh").read_bytes())
        self.assertEqual((self.home / "mock-packages").read_bytes(), package_log)
        self.assertTrue((self.service / "down").is_file())

    def test_install_replay_and_key_only_gate(self):
        self.invoke("install.sh", "--tailscale-ip", "192.0.2.17", ok=False)
        self.assertFalse((self.home / "mock-packages").exists())
        self.initialize()
        host = (self.cfg / "ssh_host_ed25519_key.pub").read_bytes()
        self.assertTrue((self.service / "down").is_file())
        self.assertEqual(stat.S_IMODE(self.keys.stat().st_mode), 0o600)
        conf = self.cfg / "sshd_config"
        self.assertIn(f"ListenAddress {VPN_IP}\n", conf.read_text())
        self.assertIn("PasswordAuthentication yes\n", conf.read_text())
        self.invoke("install.sh", "--key-only", ok=False)
        public = self.public_key()
        public.write_bytes(public.read_bytes().strip() + b"\r\n")
        self.invoke("install.sh", "--add-key", public.with_suffix(""), ok=False)
        for _ in range(2):
            self.invoke("install.sh", "--add-key", public)
        self.assertEqual(len(self.keys.read_text().splitlines()), 1)
        self.invoke("install.sh", "--key-only", ok=False)
        wrong = self.public_key("unlisted-fixture")
        fp = subprocess.check_output(["ssh-keygen", "-lf", str(wrong)], text=True).split()[1]
        log = self.state / "ssh-logs/current"
        log.write_bytes(f"Accepted publickey for fixture from {VPN_IP} port 10000 ssh2: ED25519 {fp}\r\n".encode())
        self.invoke("install.sh", "--key-only", ok=False)
        fp = subprocess.check_output(["ssh-keygen", "-lf", str(self.keys)], text=True).split()[1]
        log.write_bytes(f"Accepted publickey for fixture from {VPN_IP} port 10000 ssh2: ED25519 {fp}\r\n".encode())
        self.invoke("install.sh", "--key-only")
        self.initialize()
        self.assertIn("AuthenticationMethods publickey\n", conf.read_text())
        self.assertIn("PasswordAuthentication no\n", conf.read_text())
        self.assertEqual((self.cfg / "ssh_host_ed25519_key.pub").read_bytes(), host)
        self.assertEqual((self.home / "mock-packages").read_text().count("openssh"), 1)

    @unittest.skipUnless(shutil.which("sshd") and Path("/run/sshd").is_dir(), "нужен OpenSSH server с /run/sshd")
    def test_real_openssh_config(self):
        real_sshd = shutil.which("sshd")
        self.initialize()
        sshd = self.bin / "sshd"
        sshd.unlink()
        sshd.symlink_to(real_sshd)
        proc = subprocess.run([real_sshd, "-T", "-f", str(self.cfg / "sshd_config")],
                              capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(f"listenaddress {VPN_IP}:8022\n", proc.stdout)
        self.assertIn("passwordauthentication yes\n", proc.stdout)
        self.assertIn("pubkeyacceptedalgorithms ssh-ed25519\n", proc.stdout)

    def test_boot_supervisor_and_stop(self):
        self.initialize()
        self.command("runsv", '''
            test ! -e "/proc/$$/fd/9"
            printf "%s\\n" "$1" > "$HOME/mock-runsv"
        ''')
        self.invoke("start.sh", "--boot")
        marker = self.home / "mock-runsv"
        self.assertFalse(marker.exists())
        (self.service / "down").unlink()
        self.invoke("start.sh", "--boot")
        self.assertEqual(marker.read_text().strip(), str(self.service))
        (self.home / "mock-supervisor").touch()
        self.invoke("stop.sh")
        self.assertTrue((self.service / "down").is_file())
        self.assertIn("down", (self.home / "mock-supervisor-calls").read_text())

    def test_tailscale_boot_retry_and_previous_rule(self):
        self.initialize()
        rule = self.boot / "80-ag216-tailscale"
        rule.write_text("fixture original rule\n")
        rule.chmod(0o640)
        for _ in range(2):
            self.invoke("setup-tailscale-boot.sh")
        self.assertEqual((self.state / "tailscale-boot.previous").read_text(), "fixture original rule\n")
        self.assertEqual(stat.S_IMODE(rule.stat().st_mode), 0o700)
        self.command("python", 'test -e "$HOME/mock-vpn-ready"')
        (self.bin / "sleep").unlink()
        self.command("sleep", "true")
        self.command("am", '''
            test "$*" = "start -a com.tailscale.ipn.CONNECT_VPN -p com.tailscale.ipn"
            echo termux >> "$HOME/mock-attempts"
            exit 1
        ''')
        self.command("android-am", '''
            test "$*" = "start --user 0 -a com.tailscale.ipn.CONNECT_VPN -p com.tailscale.ipn"
            echo android >> "$HOME/mock-attempts"
            if [ "${FIXTURE_CONNECTED:-}" ]; then touch "$HOME/mock-vpn-ready"; fi
        ''')
        local_rule = self.source / "fixture-boot.sh"
        local_rule.write_text(rule.read_text().replace("/system/bin/am", '"$PREFIX/bin/android-am"'))
        (self.home / "mock-vpn-ready").touch()
        self.invoke(local_rule.name)
        log = self.home / "mock-attempts"
        self.assertFalse(log.exists())
        (self.home / "mock-vpn-ready").unlink()
        self.env["FIXTURE_CONNECTED"] = "yes"
        self.invoke(local_rule.name)
        self.assertEqual(log.read_text().splitlines(), ["termux", "android"])
        (self.home / "mock-vpn-ready").unlink()
        self.env.pop("FIXTURE_CONNECTED")
        log.write_text("")
        self.invoke(local_rule.name, ok=False)
        self.assertEqual(log.read_text().splitlines(), ["termux", "android", "termux", "android"])
        self.invoke("uninstall.sh")
        self.assertEqual(rule.read_text(), "fixture original rule\n")
        self.assertEqual(stat.S_IMODE(rule.stat().st_mode), 0o640)
        self.assertFalse((self.state / "tailscale-boot.previous").exists())

    def test_uninstall_does_not_remove_unmanaged_vpn_hook(self):
        self.initialize()
        rule = self.boot / "80-ag216-tailscale"
        rule.write_text("user hook\n")
        self.invoke("uninstall.sh")
        self.assertEqual(rule.read_text(), "user hook\n")
        self.initialize()
        self.invoke("setup-tailscale-boot.sh")
        rule.write_text("new user hook\n")
        self.invoke("setup-tailscale-boot.sh", ok=False)
        self.invoke("uninstall.sh")
        self.assertEqual(rule.read_text(), "new user hook\n")
        self.assertEqual((self.state / "tailscale-boot.previous").read_text(), "user hook\n")

    def test_uninstall_removes_only_generated_vpn_hook(self):
        self.initialize()
        rule = self.boot / "80-ag216-tailscale"
        self.invoke("setup-tailscale-boot.sh")
        self.invoke("setup-tailscale-boot.sh")
        self.assertFalse((self.state / "tailscale-boot.previous").exists())
        self.invoke("uninstall.sh")
        self.assertFalse(rule.exists())

    def test_debian_install_is_idempotent(self):
        self.initialize()
        self.command("proot-distro", '''
            case "$1" in
                install)
                    test "$*" = "install --name ag216-debian debian:bookworm"
                    mkdir -p "$PREFIX/var/lib/proot-distro/containers/ag216-debian/rootfs"
                    echo installed >> "$HOME/mock-debian"
                    ;;
                login) test "$*" = "login --isolated ag216-debian -- /bin/sh -c cat /etc/os-release; dpkg --print-architecture" ;;
            esac
        ''')
        for _ in range(2):
            self.invoke("setup-debian.sh")
        self.assertEqual((self.home / "mock-debian").read_text(), "installed\n")

    @unittest.skipUnless(shutil.which("gpg") and shutil.which("gpgconf"), "нужен GnuPG")
    def test_encrypted_restore_and_update(self):
        self.initialize()
        self.invoke("install.sh", "--add-key", self.public_key())
        saved = self.keys.read_bytes()
        (self.root / "gnupg").mkdir(mode=0o700)
        self.env.update(GNUPGHOME=str(self.root / "gnupg"), FIXTURE_PHRASE=secrets.token_urlsafe(24))
        self.addCleanup(subprocess.run, [shutil.which("gpgconf"), "--kill", "gpg-agent"],
                        env=self.env, capture_output=True, timeout=10)
        # Check the actual agent, not just the presence of the executable. CI
        # must fail on an unavailable agent when the full test suite is required.
        agent = shutil.which("gpg-agent")
        if not agent:
            if os.environ.get("AG216_REQUIRE_FULL_TESTS") == "1":
                self.fail("gpg-agent is required")
            self.skipTest("gpg-agent unavailable")
        agent_log = self.root / "gpg-agent.log"
        # The daemon can inherit stdout and stderr. Regular files let run()
        # return when the launching process exits, without waiting for pipe EOF.
        with agent_log.open("wb") as stream:
            probe = subprocess.run([agent, "--daemon", "--verbose"], env=self.env,
                                   stdout=stream, stderr=subprocess.STDOUT, timeout=10)
        if probe.returncode:
            detail = agent_log.read_text(errors="replace")
            if os.environ.get("AG216_REQUIRE_FULL_TESTS") == "1":
                self.fail(detail)
            if "Operation not permitted" in detail or "Permission denied" in detail:
                self.skipTest("environment prohibits GnuPG agent socket")
            self.fail(detail)
        self.command("tty", "echo /dev/null")
        self.command("gpg", f'''
            exec {shlex.quote(shutil.which("gpg"))} --batch --yes --pinentry-mode loopback \\
                --passphrase-fd 3 "$@" 3<<PASSPHRASE
$FIXTURE_PHRASE
PASSPHRASE
        ''')
        self.invoke("backup.sh", "settings")
        backup = next((self.home / "ag216-backups").glob("settings-*.gpg"))
        self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)
        self.assertNotIn(saved, backup.read_bytes())
        self.keys.write_bytes(b"")
        self.invoke("backup.sh", "--restore-settings", backup, stdin="RESTORE\n")
        self.assertEqual(self.keys.read_bytes(), saved)
        bad = self.root / "fixture-invalid.gpg"
        bad.write_bytes(b"incomplete archived data")
        self.invoke("backup.sh", "--restore-settings", bad, ok=False)
        self.assertEqual(self.keys.read_bytes(), saved)
        self.invoke("update.sh")
        self.assertTrue((self.service / "down").is_file())

    def test_uninstall_preserves_user_files(self):
        self.initialize()
        data = self.home / "ag216-apps" / "fixture.txt"
        data.write_text("fixture data\n")
        self.invoke("uninstall.sh")
        self.assertFalse((self.boot / "90-ag216-server").exists())
        self.assertTrue(self.cfg.is_dir())
        self.invoke("uninstall.sh", "--purge-config", stdin="PURGE\n")
        self.assertFalse(self.cfg.exists())
        self.assertEqual(data.read_text(), "fixture data\n")


if __name__ == "__main__":
    unittest.main()
