"""Установка и управление панелью Android TV Server."""

import argparse
import fcntl
import logging
import os
import secrets
import shlex
import subprocess
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

import state
from server import App, DashboardServer, password_digest

BUNDLE = state.HOME / ".local/share/ag216-dashboard/ag216-dashboard.pyz"
SERVICE = state.DATA / "service"
BOOT = state.HOME / ".termux/boot/97-ag216-dashboard"

# Используем то же управление runit, что и у OpenSSH.
MANAGE = """
source "$HOME/.local/share/ag216-server/common.sh"
require_termux
STATE="$HOME/.local/state/ag216-dashboard"
SERVICE="$STATE/service"
lock_admin
case "$1" in
    start) start_service ;;
    stop) stop_service ;;
    restart)
        if [[ ! -e $SERVICE/down ]] && sv_status >/dev/null; then
            "$PREFIX/bin/sv" -w 18 restart "$SERVICE"
        else
            start_service
        fi
        ;;
esac
"""


def manage(action):
    subprocess.run([str(state.PREFIX / "bin/bash"), "-c", MANAGE, "ag216-dashboard", action], check=True)


def setup():
    if not (state.SERVER_APP / "status.sh").is_file() or not (state.PREFIX / "bin/runsv").is_file():
        raise ValueError("Сначала установите Android TV Server в Termux.")
    address = state.vpn_ip()
    state.initialize()
    fresh_password = None
    if not state.CONFIG.exists():
        fresh_password = secrets.token_urlsafe(18)
        state.save_config({"password_digest": password_digest(fresh_password)})
    source = Path(sys.argv[0]).resolve()
    changed = False
    if source != BUNDLE:
        payload = source.read_bytes()
        changed = not BUNDLE.exists() or BUNDLE.read_bytes() != payload
        if changed:
            state.save(BUNDLE, payload)

    quote = shlex.quote
    shell = f"#!{state.PREFIX}/bin/sh\n"
    command = f"{quote(str(state.PREFIX / 'bin/python'))} {quote(str(BUNDLE))} serve"
    state.save(SERVICE / "run", (shell + f"exec {command}\n").encode(), 0o700)
    state.save(SERVICE / "finish", (shell + f"exec {quote(str(state.PREFIX / 'bin/sleep'))} 10\n").encode(), 0o700)
    state.save(BOOT, (shell +
        f"test ! -e {quote(str(SERVICE / 'down'))} || exit 0\n"
        f"exec {quote(str(state.PREFIX / 'bin/runsv'))} {quote(str(SERVICE))}\n").encode(), 0o700)

    if fresh_password:
        print("Логин панели — admin")
        print(f"Пароль панели — {fresh_password}", flush=True)
    print(f"Адрес панели — http://{address}:{state.PORT}/", flush=True)
    manage("restart" if changed else "start")
    print("Служба панели запущена. Если адрес не открывается, проверь правило доступа Tailscale.")


def change_password():
    settings = state.config()
    password = secrets.token_urlsafe(18)
    settings["password_digest"] = password_digest(password)
    state.save_config(settings)
    print("Логин панели — admin")
    print(f"Новый пароль панели — {password}")


def configure_wol():
    settings = state.config()
    mac = input("MAC-адрес сетевой карты ноутбука — ").strip()
    broadcast = input("Широковещательный адрес сети [255.255.255.255] — ").strip() or "255.255.255.255"
    settings["wol"] = state.wol_settings(mac, broadcast)
    state.save_config(settings)
    print("Кнопка «Разбудить» доступна в панели.")


def serve():
    logger = logging.getLogger("ag216-dashboard")
    logger.setLevel(logging.INFO)
    handler = RotatingFileHandler(state.DATA / "dashboard.log", maxBytes=65536, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logger.addHandler(handler)
    app = App()
    try:
        with DashboardServer((state.vpn_ip(), state.PORT), app) as httpd:
            threading.Thread(target=app.monitor.loop, daemon=True, name="network-monitor").start()
            logger.info("Панель принимает соединения на %s.", httpd.authority)
            httpd.serve_forever()
    except OSError as exc:
        logger.error("Сокет панели недоступен. Код %s.", exc.errno)
        return 1
    finally:
        app.monitor.stop.set()
    return 0


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    actions = {
        "setup": setup, "start": lambda: manage("start"), "stop": lambda: manage("stop"),
        "password": change_password, "wol": configure_wol, "serve": serve,
    }
    parser.add_argument("action", choices=actions)
    action = parser.parse_args().action
    try:
        if action in ("setup", "password", "wol"):
            state.DATA.mkdir(parents=True, mode=0o700, exist_ok=True)
            with (state.DATA / "config.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                return actions[action]() or 0
        return actions[action]() or 0
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        print(f"Панель: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
