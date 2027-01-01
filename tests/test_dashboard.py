"""HTTP, состояние и браузерные проверки панели с синтетическими данными."""

import base64
import importlib.util
import json
import os
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipapp
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dashboard"))
import state
from server import App, DashboardServer, password_digest
importlib.import_module("ag216_web")
sys.path.pop(0)

CHROMIUM = os.environ.get("AG216_CHROMIUM") or shutil.which("chromium") or shutil.which("google-chrome")


class DashboardTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="ag216-dashboard-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.backups = self.root / "backups"
        self.backups.mkdir()
        state_paths = patch.multiple(state, DATA=self.root, DB=self.root / "dashboard.sqlite3",
                                     CONFIG=self.root / "config.json", BACKUPS=self.backups)
        state_paths.start()
        self.addCleanup(state_paths.stop)

        self.password = secrets.token_urlsafe(18)
        state.save_config({"password_digest": password_digest(self.password)})
        self.app = App()
        now = int(time.time())
        self.app.metrics = {
            "cpu": 12.5,
            "memory_total": 2048,
            "memory_available": 1024,
            "temperatures": [{"name": "cpu_thermal_zone", "celsius": 46.5}],
            "disk_total": 12 * 1024**3,
            "disk_free": 7 * 1024**3,
            "uptime": 5400,
            "sampled": now,
        }
        self.app.metrics_at = time.monotonic() + 300
        self.app.monitor.last = (True, now)
        with state.database() as conn:
            conn.executemany("INSERT INTO events(kind,created) VALUES(?,?)",
                             [("boot", now - 5400), ("offline", now - 600), ("online", now - 360)])
        self.server = DashboardServer(("127.0.0.1", 0), self.app)
        self.base = self.server.origin
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, path, status=200, payload=None, headers=None, authenticated=True):
        request_headers = {}
        if authenticated:
            request_headers["Authorization"] = "Basic " + base64.b64encode(f"admin:{self.password}".encode()).decode()
        if payload is not None:
            request_headers.update({"Origin": self.base, "Content-Type": "application/json"})
        request_headers.update(headers or {})
        body = json.dumps(payload).encode() if payload is not None else None
        try:
            response = urlopen(Request(self.base + path, data=body, headers=request_headers), timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            self.assertEqual(response.code, status)
            return response.read(), response.headers

    def test_authentication_and_origin(self):
        self.request("/", 401, authenticated=False)
        self.request("/api/panel", 401, authenticated=False)
        self.request("/", 400, headers={"Host": "external.example"})
        _, headers = self.request("/")
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.request("/api/notes", 403, {"title": "Сторонний запрос"},
                     headers={"Origin": "https://external.example"})
        self.assertEqual(state.notes(), [])
        self.assertEqual(stat.S_IMODE(state.CONFIG.stat().st_mode), 0o600)
        self.assertNotIn(self.password, state.CONFIG.read_text())

    def test_notes_and_http_validation(self):
        self.request("/api/notes", 400, {"title": "Тест", "url": "javascript:alert(1)"})
        self.request("/api/notes", 400, {"title": "Тест", "url": f"https://{secrets.token_hex(4)}@example.com"})
        self.request("/api/notes", payload={"title": "Тестовая ссылка", "body": "Синтетические данные", "url": "https://example.com"})
        data, _ = self.request("/api/panel")
        records = json.loads(data)["notes"]
        self.assertEqual(records[0]["title"], "Тестовая ссылка")
        self.request("/api/notes/delete", 400, {"id": True})
        self.request("/api/notes/delete", payload={"id": records[0]["id"]})
        self.assertEqual(state.notes(), [])

    def test_download_confined_to_ready_archives(self):
        name = "settings-fixture.tar.gz.gpg"
        payload = b"fixture file contents"
        (self.backups / name).write_bytes(payload)
        (self.backups / "apps-hidden.tar.gz.gpg").symlink_to(state.CONFIG)
        (self.backups / "other.dat").write_bytes(payload)
        data, _ = self.request("/api/panel")
        self.assertEqual([x["name"] for x in json.loads(data)["backups"]], [name])
        self.assertEqual(self.request("/backup/" + name)[0], payload)
        self.request("/backup/apps-hidden.tar.gz.gpg", 404)
        self.request("/backup/%2e%2e/config.json", 404)
        self.request("/backup/other.dat", 404)

    def test_network_transitions(self):
        with state.database() as conn:
            conn.execute("DELETE FROM events")
        monitor = state.Monitor()
        with patch.object(state, "reachable", side_effect=[True, False, False, True]), \
             patch.object(monitor.stop, "wait", side_effect=[False, False, False, True]):
            monitor.loop()
        self.assertEqual([event["kind"] for event in state.events()], ["online", "offline", "online", "boot"])
        self.assertIs(monitor.last[0], True)

    def test_wake_packet_and_request_limit(self):
        # Локально администрируемый MAC генерируется для каждого прогона.
        mac = b"\x02" + secrets.token_bytes(5)
        config = state.config()
        config["wol"] = state.wol_settings(mac.hex(), "255.255.255.255")
        self.request("/api/wake", 400, {})
        state.save_config(config)
        with patch.object(state.socket, "socket") as socket:
            state.send_wol(config["wol"])
            data, address = socket.return_value.__enter__.return_value.sendto.call_args.args
            self.assertEqual(data, b"\xff" * 6 + mac * 16)
            self.assertEqual(address, ("255.255.255.255", 9))
        with patch.object(state, "send_wol") as send:
            self.request("/api/wake", 200, {})
            self.request("/api/wake", 400, {})
            send.assert_called_once_with(config["wol"])

    def test_zipapp_contains_web_assets(self):
        package = self.root / "dashboard.pyz"
        zipapp.create_archive(ROOT / "dashboard", package, compressed=True,
                              filter=lambda path: "__pycache__" not in path.parts)
        with ZipFile(package) as z:
            self.assertIsNone(z.testzip())
            self.assertIn("ag216_web/index.html", z.namelist())
            self.assertIn("ag216_web/app.js", z.namelist())
            self.assertIn("ag216_web/app.css", z.namelist())
        p = subprocess.run([sys.executable, str(package), "--help"], check=True, text=True,
                           capture_output=True, timeout=10)
        self.assertIn("setup", p.stdout)

    @unittest.skipUnless(CHROMIUM and importlib.util.find_spec("playwright"), "нужны Chromium и Playwright")
    def test_browser_mobile_and_notes(self):
        from playwright.sync_api import sync_playwright

        # Some environments install only a wrapper without the actual browser.
        # Fail real test errors; skip only an absent executable on optional runs.
        version = subprocess.run([CHROMIUM, "--version"], capture_output=True, text=True, timeout=10)
        if version.returncode:
            if os.environ.get("AG216_REQUIRE_FULL_TESTS") == "1":
                self.fail(version.stderr)
            if version.returncode == 127:
                self.skipTest("Chromium executable unavailable")
            self.fail(version.stderr)
        problems = []
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=CHROMIUM, args=["--no-sandbox", "--disable-dev-shm-usage"])
            try:
                context = browser.new_context(http_credentials={
                    "username": "admin", "password": self.password, "origin": self.base,
                }, viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
                page = context.new_page()
                page.on("pageerror", lambda exc: problems.append(str(exc)))
                page.goto(self.base, wait_until="networkidle")
                self.assertEqual(page.title(), "Android TV Server")
                page.get_by_text("Интернет доступен", exact=True).first.wait_for()
                for width in (320, 390, 768, 1024, 1440):
                    page.set_viewport_size({"width": width, "height": 900})
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width)
                page.get_by_role("link", name="К статусу приставки").focus()
                page.keyboard.press("Tab")
                self.assertEqual(page.evaluate("document.activeElement.getAttribute('aria-label')"),
                                 "Android TV Server, к статусу")
                page.get_by_label("Название").fill("Тестовая заметка")
                page.get_by_label("Заметка").fill("Проверка сохранения")
                page.get_by_role("button", name="Сохранить").click()
                page.get_by_text("Запись сохранена.").wait_for()
                page.get_by_text("Тестовая заметка", exact=True).wait_for()
                page.once("dialog", lambda dialog: dialog.accept())
                page.get_by_role("button", name="Удалить запись «Тестовая заметка»").click()
                page.get_by_text("Запись удалена.").wait_for()
                page.get_by_text("Тестовая заметка", exact=True).wait_for(state="detached")
                axe = os.environ.get("AG216_AXE_PATH")
                if axe:
                    page.evaluate(Path(axe).read_text(encoding="utf-8"))
                    violations = page.evaluate("""
                        async () => (await axe.run({
                            runOnly: {type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]}
                        })).violations.map(item => item.id)
                    """)
                    self.assertEqual(violations, [])
                self.assertEqual(problems, [])
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
