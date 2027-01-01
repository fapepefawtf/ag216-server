"""Данные, метрики и сетевые проверки панели Android TV Server."""

import contextlib
import ipaddress
import json
import os
import re
import shutil
import socket
import sqlite3
import stat
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

HOME = Path.home()
PREFIX = Path(os.environ.get("PREFIX", "/data/data/com.termux/files/usr"))
SERVER_APP = HOME / ".local/share/ag216-server"
SERVER_CONFIG = HOME / ".config/ag216-server/sshd_config"
DATA = HOME / ".local/state/ag216-dashboard"
CONFIG = DATA / "config.json"
DB = DATA / "dashboard.sqlite3"
BACKUPS = HOME / "ag216-backups"
PORT = 8080
BACKUP_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,170}\.tar\.gz\.gpg")
PROBES = ("https://example.com/", "https://connectivitycheck.gstatic.com/generate_204")
LOCAL_NETS = tuple(ipaddress.IPv4Network(cidr) for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def save(path, content, mode=0o600):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".new-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as file:
            os.fchmod(file.fileno(), mode)
            file.write(content)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def config():
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def save_config(value):
    save(CONFIG, json.dumps(value, ensure_ascii=False).encode())


def vpn_ip():
    for line in SERVER_CONFIG.read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0] == "ListenAddress":
            address = ipaddress.IPv4Address(fields[1])
            if address in ipaddress.IPv4Network("100.64.0.0/10"):
                return str(address)
    raise ValueError("В настройках SSH не найден один IPv4-адрес Tailscale.")


@contextlib.contextmanager
def database():
    conn = sqlite3.connect(DB, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def initialize():
    DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
    with database() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                body TEXT NOT NULL,
                url TEXT NOT NULL,
                created INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY,
                kind TEXT NOT NULL,
                created INTEGER NOT NULL
            );
        """)


def add_note(record):
    title = record.get("title", "")
    body = record.get("body", "")
    url = record.get("url", "")
    if not all(isinstance(value, str) for value in (title, body, url)):
        raise ValueError("Проверь поля записи.")
    title, body, url = title.strip(), body.strip(), url.strip()
    if not title or len(title) > 100 or len(body) > 2000 or len(url) > 1500:
        raise ValueError("Нужно название. Проверь длину полей.")
    if url:
        try:
            link = urlsplit(url)
            if link.scheme not in ("http", "https") or not link.hostname or link.username or link.password:
                raise ValueError
            _ = link.port
            if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url) or "\\" in url:
                raise ValueError
        except ValueError:
            raise ValueError("Ссылка должна начинаться с https:// или http://.") from None
    with database() as conn:
        conn.execute("INSERT INTO notes(title,body,url,created) VALUES(?,?,?,?)", (title, body, url, int(time.time())))


def delete_note(note_id):
    if type(note_id) is not int or not 1 <= note_id <= 2**63 - 1:
        raise ValueError("Запись не найдена.")
    with database() as conn:
        if not conn.execute("DELETE FROM notes WHERE id=?", (note_id,)).rowcount:
            raise ValueError("Запись уже удалена.")


def notes():
    with database() as conn:
        return [dict(row) for row in conn.execute("SELECT id,title,body,url,created FROM notes ORDER BY id DESC LIMIT 100")]


def boot_seconds():
    if hasattr(time, "CLOCK_BOOTTIME"):
        with contextlib.suppress(OSError):
            return int(time.clock_gettime(time.CLOCK_BOOTTIME))
    return int(time.monotonic())


def record_boot():
    started = int(time.time()) - boot_seconds()
    with database() as conn:
        previous = conn.execute("SELECT created FROM events WHERE kind='boot' ORDER BY id DESC LIMIT 1").fetchone()
        if not previous or abs(previous["created"] - started) > 120:
            conn.execute("INSERT INTO events(kind,created) VALUES('boot',?)", (started,))


def events():
    with database() as conn:
        return [dict(row) for row in conn.execute("SELECT kind,created FROM events ORDER BY id DESC LIMIT 40")]


def reachable():
    for url in PROBES:
        try:
            with urlopen(Request(url, method="HEAD"), timeout=5):
                return True
        except HTTPError:
            return True
        except OSError:
            continue
    return False


class Monitor:
    def __init__(self):
        self.last = (None, None)
        self.stop = threading.Event()

    def loop(self):
        record_boot()
        while not self.stop.is_set():
            online = reachable()
            checked = int(time.time())
            kind = "online" if online else "offline"
            if online != self.last[0]:
                with database() as conn:
                    last = conn.execute("SELECT kind FROM events ORDER BY id DESC LIMIT 1").fetchone()
                    if not last or last["kind"] != kind:
                        conn.execute("INSERT INTO events(kind,created) VALUES(?,?)", (kind, checked))
                        conn.execute("DELETE FROM events WHERE id < (SELECT MAX(id)-999 FROM events)")
            self.last = (online, checked)
            if self.stop.wait(60):
                break


def collect_metrics():
    disk = shutil.disk_usage(HOME)
    result = {
        "cpu": None, "memory_total": None, "memory_available": None, "temperatures": [],
        "disk_total": disk.total, "disk_free": disk.free, "uptime": boot_seconds(), "sampled": int(time.time()),
    }
    try:
        proc = subprocess.run(
            [str(PREFIX / "bin/bash"), str(SERVER_APP / "status.sh")],
            capture_output=True, text=True, errors="replace", timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return result
    for line in proc.stdout.splitlines():
        if line.startswith("CPU,"):
            match = re.search(r"([0-9.,]+)%", line)
            if match:
                result["cpu"] = float(match[1].replace(",", "."))
        if line.startswith("RAM: всего"):
            sizes = re.findall(r"(\d+) МиБ", line)
            if sizes:
                result["memory_total"] = int(sizes[0])
            if len(sizes) == 2:
                result["memory_available"] = int(sizes[1])
        if line.startswith("Температура "):
            name, _, value = line.removeprefix("Температура ").rpartition(": ")
            if name and value.endswith(" °C"):
                with contextlib.suppress(ValueError):
                    result["temperatures"].append({"name": name, "celsius": float(value.removesuffix(" °C").replace(",", "."))})
    return result


def archives():
    if not BACKUPS.is_dir():
        return []
    entries = []
    for path in BACKUPS.iterdir():
        if not BACKUP_NAME.fullmatch(path.name):
            continue
        with contextlib.suppress(OSError):
            info = path.lstat()
            if stat.S_ISREG(info.st_mode):
                entries.append({"name": path.name, "size": info.st_size, "created": int(info.st_mtime)})
    return sorted(entries, key=lambda a: a["created"], reverse=True)[:30]


def backup_file(name):
    if not BACKUP_NAME.fullmatch(name):
        raise FileNotFoundError
    handle = os.open(BACKUPS / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    file = os.fdopen(handle, "rb")
    if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
        file.close()
        raise FileNotFoundError
    return file


def wol_settings(mac, broadcast):
    normalized = mac.lower().replace(":", "").replace("-", "")
    if not re.fullmatch(r"[a-f0-9]{12}", normalized) or normalized in ("0" * 12, "f" * 12):
        raise ValueError("Укажи MAC-адрес сетевой карты ноутбука.")
    destination = ipaddress.IPv4Address(broadcast)
    if str(destination) != "255.255.255.255" and not any(destination in net for net in LOCAL_NETS):
        raise ValueError("Укажи широковещательный IPv4 домашней сети.")
    return {"mac": normalized, "broadcast": str(destination)}


def send_wol(settings):
    packet = b"\xff" * 6 + bytes.fromhex(settings["mac"]) * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, (settings["broadcast"], 9))
