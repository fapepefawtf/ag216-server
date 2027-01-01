"""HTTP-интерфейс панели. Слушатель привязан к адресу Tailscale."""

import base64
import binascii
import contextlib
import hashlib
import hmac
import json
import logging
import os
import shutil
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from urllib.parse import unquote, urlsplit

import state

LOG = logging.getLogger("ag216-dashboard")
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/icon.png": ("icon.png", "image/png"),
}


def password_digest(password):
    return hashlib.sha256(f"admin:{password}".encode()).hexdigest()


class App:
    def __init__(self):
        state.initialize()
        self.monitor = state.Monitor()
        self.metrics_lock = threading.Lock()
        self.metrics = None
        self.metrics_at = 0
        self.wake_lock = threading.Lock()
        self.last_wake = float("-inf")
        self.assets = {
            route: (files("ag216_web").joinpath(name).read_bytes(), content_type)
            for route, (name, content_type) in ASSETS.items()
        }

    def overview(self):
        with self.metrics_lock:
            if self.metrics is None or time.monotonic() - self.metrics_at > 15:
                self.metrics = state.collect_metrics()
                self.metrics_at = time.monotonic()
            metrics = self.metrics
        online, checked = self.monitor.last
        return {
            "metrics": metrics,
            "network": {"online": online, "checked": checked},
            "events": state.events(),
            "notes": state.notes(),
            "backups": state.archives(),
            "wake_configured": bool(state.config().get("wol")),
        }

    def wake(self):
        settings = state.config().get("wol")
        if not settings:
            raise ValueError("Wake-on-LAN ещё не настроен.")
        with self.wake_lock:
            if time.monotonic() - self.last_wake < 5:
                raise ValueError("Пакет уже отправлен. Подожди несколько секунд.")
            state.send_wol(settings)
            self.last_wake = time.monotonic()


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, app):
        super().__init__(address, Handler)
        self.app = app
        self.authority = f"{address[0]}:{self.server_port}"
        self.origin = f"http://{self.authority}"

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(15)
        return connection, address


class Handler(BaseHTTPRequestHandler):
    server_version = "AndroidTVServer"

    def log_request(self, *args):
        return

    def log_error(self, *args):
        return

    def response_headers(self, status, content_type, length, extra=()):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
                         "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        for key, value in extra:
            self.send_header(key, value)
        self.end_headers()

    def reply(self, body, content_type, status=200, extra=()):
        self.response_headers(status, content_type, len(body), extra)
        if self.command != "HEAD":
            self.wfile.write(body)

    def json_reply(self, value, status=200):
        self.reply(json.dumps(value, ensure_ascii=False).encode(), "application/json; charset=utf-8", status)

    def authorized(self):
        if self.headers.get("Host") != self.server.authority:
            self.json_reply({"error": "Открой панель по её адресу Tailscale."}, 400)
            return False
        header = self.headers.get("Authorization", "")
        scheme, _, encoded = header.partition(" ")
        supplied = ""
        if scheme.lower() == "basic" and 0 < len(encoded) < 256:
            with contextlib.suppress(ValueError, binascii.Error):
                supplied = hashlib.sha256(base64.b64decode(encoded, validate=True)).hexdigest()
        if hmac.compare_digest(supplied, state.config()["password_digest"]):
            return True
        self.reply(
            "Введи логин и пароль панели.".encode(), "text/plain; charset=utf-8", 401,
            (("WWW-Authenticate", 'Basic realm="Android TV Server", charset="UTF-8"'),),
        )
        return False

    def download(self, name):
        try:
            file = state.backup_file(name)
        except OSError:
            self.json_reply({"error": "Архив не найден."}, 404)
            return
        with file:
            self.response_headers(
                200, "application/octet-stream", os.fstat(file.fileno()).st_size,
                (("Content-Disposition", f'attachment; filename="{name}"'),),
            )
            if self.command != "HEAD":
                shutil.copyfileobj(file, self.wfile)

    def do_GET(self):
        try:
            if not self.authorized():
                return
            path = urlsplit(self.path).path
            if path in self.server.app.assets:
                self.reply(*self.server.app.assets[path])
            elif path == "/api/panel":
                self.json_reply(self.server.app.overview())
            elif path.startswith("/backup/"):
                self.download(unquote(path.removeprefix("/backup/")))
            else:
                self.json_reply({"error": "Страница не найдена."}, 404)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        except (ValueError, KeyError, OSError, sqlite3.Error):
            LOG.error("Не удалось прочитать данные панели.")
            self.json_reply({"error": "Данные панели временно недоступны."}, 500)

    do_HEAD = do_GET

    def do_POST(self):
        try:
            if not self.authorized():
                return
            if self.headers.get("Origin") != self.server.origin or self.headers.get_content_type() != "application/json":
                self.json_reply({"error": "Запрос должен исходить со страницы панели."}, 403)
                return
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 16384:
                self.json_reply({"error": "Запрос слишком большой или пустой."}, 400)
                return
            try:
                payload = json.loads(self.rfile.read(size))
            except (UnicodeError, ValueError):
                self.json_reply({"error": "Некорректные данные запроса."}, 400)
                return
            if not isinstance(payload, dict):
                self.json_reply({"error": "Некорректные данные запроса."}, 400)
                return

            route = urlsplit(self.path).path
            if route == "/api/notes":
                state.add_note(payload)
            elif route == "/api/notes/delete":
                state.delete_note(payload.get("id"))
            elif route == "/api/wake":
                self.server.app.wake()
            else:
                self.json_reply({"error": "Действие не найдено."}, 404)
                return
            self.json_reply({"ok": True})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        except ValueError as exc:
            self.json_reply({"error": str(exc)}, 400)
        except (KeyError, OSError, sqlite3.Error):
            LOG.error("Не удалось выполнить действие панели.")
            self.json_reply({"error": "Действие не выполнено. Попробуй позже."}, 500)
