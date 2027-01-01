#!/usr/bin/env python3
"""Личный Telegram-бот Android TV Server. Настройка выполняется в терминале приставки."""

import argparse
import fcntl
import getpass
import hmac
import json
import logging
import os
import re
import secrets
import shlex
import subprocess
import tempfile
import time
import warnings
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

HOME = Path.home()
PREFIX = Path(os.environ.get("PREFIX", "/data/data/com.termux/files/usr"))
STATUS_SCRIPT = HOME / ".local/share/ag216-server/status.sh"
DATA = HOME / ".local/state/ag216-telegram"
CONFIG = DATA / "config.json"
BOT = HOME / ".local/share/ag216-telegram/telegram-status-bot.py"
SERVICE = DATA / "service"
BOOT = HOME / ".termux/boot/95-ag216-telegram"
HELP = "/ping — проверить бота\n/status — CPU, память, диск, температуры и SSH"
TOKEN_PATTERN = re.compile(r"[0-9]+:[A-Za-z0-9_-]{20,100}")


class LocalError(Exception):
    pass


class TelegramError(Exception):
    def __init__(self, code=0, retry_after=0):
        self.code = code
        self.retry_after = retry_after


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Telegram:
    def __init__(self, token):
        if not TOKEN_PATTERN.fullmatch(token):
            raise LocalError("Формат токена BotFather не распознан.")
        self.base = f"https://api.telegram.org/bot{token}/"
        self.opener = build_opener(NoRedirect())

    def call(self, method, **arguments):
        req = Request(
            self.base + method,
            data=json.dumps(arguments).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with self.opener.open(req, timeout=arguments.get("timeout", 0) + 10) as response:
                payload = json.loads(response.read(2_000_000))
        except HTTPError as exc:
            with exc:
                try:
                    retry_after = int(json.loads(exc.read(65536)).get("parameters", {}).get("retry_after", 0))
                except (OSError, ValueError, TypeError, AttributeError):
                    retry_after = 0
            raise TelegramError(exc.code, retry_after) from None
        except (URLError, OSError, ValueError):
            raise TelegramError() from None
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            raise TelegramError()
        return payload.get("result")

    def updates(self, offset, timeout=25):
        arguments = {"timeout": timeout, "limit": 20, "allowed_updates": ["message"]}
        if offset is not None:
            arguments["offset"] = offset
        items = self.call("getUpdates", **arguments)
        if not isinstance(items, list):
            raise TelegramError()
        return items

    def send(self, chat_id, text):
        self.call("sendMessage", chat_id=chat_id, text=text)


def save(path, text, mode=0o600):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".new-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            os.fchmod(file.fileno(), mode)
            file.write(text)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def private_sender(update):
    message = update.get("message", {})
    chat = message.get("chat", {})
    sender = message.get("from", {})
    user_id = sender.get("id")
    if chat.get("type") == "private" and type(user_id) is int and user_id > 0 and chat.get("id") == user_id:
        return user_id, message.get("text", "")
    return None, ""


def pair(api):
    identity = api.call("getMe")
    username = identity.get("username") if isinstance(identity, dict) else None
    if not username:
        raise LocalError("Telegram не вернул имя бота.")
    code = "/pair " + secrets.token_urlsafe(12)
    print(f"Открой личный чат с @{username} и отправь туда эту команду.", flush=True)
    print(code, flush=True)
    deadline = time.monotonic() + 180
    offset = None
    while time.monotonic() < deadline:
        for update in api.updates(offset, timeout=15):
            offset = update["update_id"] + 1
            user_id, text = private_sender(update)
            if user_id and isinstance(text, str) and hmac.compare_digest(text.encode(), code.encode()):
                return user_id, offset
    raise LocalError("Время привязки истекло. Запусти setup снова.")


def status_text():
    try:
        result = subprocess.run(
            [str(PREFIX / "bin/bash"), str(STATUS_SCRIPT)],
            capture_output=True, text=True, errors="replace", timeout=12,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "Не удалось получить статус. Проверь status.sh в Termux."
    if result.returncode or not result.stdout.strip():
        return "Не удалось получить статус. Проверь status.sh в Termux."
    # Журнал привязки и пути супервизора остаются на приставке.
    lines = result.stdout.splitlines()
    values = [line for line in lines if line.startswith((
        "Android ", "CPU", "RAM", "Filesystem ", "/dev/", "Температура",
        "SSH ", "Автозапуск SSH", "Супервизор SSH",
    ))]
    return "Android TV Server\n\n" + "\n".join(values)[:3500]


def response_for(text):
    if not isinstance(text, str):
        return None
    command = text.partition(" ")[0].partition("@")[0]
    if command == "/status":
        return status_text()
    if command == "/ping":
        return "Android TV Server на связи."
    if command in ("/start", "/help"):
        return HELP
    return None


def run():
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    api = Telegram(config["token"])
    owner_id = config["owner_id"]
    offset_file = DATA / "offset"
    offset = int(offset_file.read_text()) if offset_file.exists() else config["offset"]

    log = logging.getLogger("ag216-telegram")
    log.setLevel(logging.INFO)
    handler = RotatingFileHandler(DATA / "bot.log", maxBytes=65536, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    log.addHandler(handler)
    previous_error = None

    while True:
        try:
            for update in api.updates(offset):
                user_id, text = private_sender(update)
                if user_id == owner_id:
                    reply = response_for(text)
                    if reply:
                        api.send(owner_id, reply)
                offset = update["update_id"] + 1
                save(offset_file, str(offset))
            if previous_error is not None:
                log.info("Связь с Telegram восстановилась.")
                previous_error = None
        except TelegramError as exc:
            if previous_error != exc.code:
                log.warning("Сбой связи с Telegram. Код %s.", exc.code or "недоступен")
                previous_error = exc.code
            time.sleep(max(5, min(exc.retry_after, 300)))


def setup():
    if not STATUS_SCRIPT.is_file() or not (PREFIX / "bin/runsv").is_file():
        raise LocalError("Сначала установите Android TV Server в Termux.")
    if CONFIG.exists():
        raise LocalError("Бот уже настроен. Для запуска используй команду start.")
    if not os.isatty(0):
        raise LocalError("Для ввода токена открой интерактивный SSH-сеанс или Termux.")

    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            token = getpass.getpass("Токен BotFather (ввод скрыт): ").strip()
        except getpass.GetPassWarning:
            raise LocalError("Терминал не поддерживает скрытый ввод токена.") from None
    api = Telegram(token)
    owner_id, offset = pair(api)

    save(BOT, Path(__file__).read_text(encoding="utf-8"))
    quote = shlex.quote
    save(SERVICE / "run", f"#!{PREFIX}/bin/sh\nexec {quote(str(PREFIX / 'bin/python'))} {quote(str(BOT))} run\n", 0o700)
    save(SERVICE / "finish", f"#!{PREFIX}/bin/sh\nexec {quote(str(PREFIX / 'bin/sleep'))} 10\n", 0o700)
    save(BOOT, f"#!{PREFIX}/bin/sh\n"
         f"test -f {quote(str(CONFIG))} || exit 0\n"
         f"test ! -e {quote(str(SERVICE / 'down'))} || exit 0\n"
         f"exec {quote(str(PREFIX / 'bin/runsv'))} {quote(str(SERVICE))}\n", 0o700)
    save(DATA / "offset", str(offset))
    save(CONFIG, json.dumps({"token": token, "owner_id": owner_id, "offset": offset}))
    start()
    print("Бот привязан. Отправь ему /ping или /status.")


def supervisor_exists():
    return subprocess.run(
        [str(PREFIX / "bin/sv"), "status", str(SERVICE)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ).returncode == 0


def start():
    if not CONFIG.is_file():
        raise LocalError("Сначала выполни setup.")
    (SERVICE / "down").unlink(missing_ok=True)
    if not supervisor_exists():
        subprocess.Popen(
            [str(PREFIX / "bin/runsv"), str(SERVICE)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    for _ in range(25):
        if supervisor_exists():
            subprocess.run([str(PREFIX / "bin/sv"), "-w", "5", "start", str(SERVICE)], check=True)
            return
        time.sleep(0.2)
    raise LocalError("Супервизор бота не запустился.")


def stop():
    if not CONFIG.is_file():
        raise LocalError("Бот ещё не настроен.")
    (SERVICE / "down").touch(mode=0o600)
    if supervisor_exists():
        subprocess.run([str(PREFIX / "bin/sv"), "-w", "15", "stop", str(SERVICE)], check=True)
    print("Бот остановлен. Команда start снова включит его и его автозапуск.")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    actions = {"setup": setup, "start": start, "stop": stop, "run": run}
    parser.add_argument("action", choices=actions)
    action = parser.parse_args().action
    try:
        if action == "run":
            run()
        else:
            DATA.mkdir(parents=True, mode=0o700, exist_ok=True)
            with (DATA / "control.lock").open("a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise LocalError("Уже выполняется другая команда управления ботом.") from None
                actions[action]()
        return 0
    except LocalError as exc:
        print(exc)
    except TelegramError as exc:
        print(f"Telegram недоступен. Код {exc.code or 'не получен'}.")
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError):
        print("Операция бота не завершилась. Проверь установку и локальный журнал.")
    except KeyboardInterrupt:
        return 130
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
