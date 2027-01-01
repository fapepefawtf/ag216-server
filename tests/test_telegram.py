"""Локальные проверки Telegram-бота с подставным Bot API."""

import contextlib
import importlib.util
import io
import json
import logging
import secrets
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ag216_telegram_fixture", ROOT / "telegram-status-bot.py")
bot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bot)


def fake_update(number, user, text, chat_type="private"):
    return {"update_id": number, "message": {"chat": {"type": chat_type, "id": user},
                                           "from": {"id": user}, "text": text}}


class TelegramBotTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="ag216-telegram-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.token = str(secrets.randbelow(900_000) + 100_000) + ":" + secrets.token_urlsafe(24)
        settings = patch.multiple(bot, DATA=self.root, CONFIG=self.root / "config.json",
                                  STATUS_SCRIPT=self.root / "status.sh", PREFIX=self.root / "prefix")
        settings.start()
        self.addCleanup(settings.stop)

    def test_api_errors_hide_token(self):
        api = bot.Telegram(self.token)
        with patch.object(api.opener, "open", side_effect=URLError(api.base)):
            with self.assertRaises(bot.TelegramError) as err:
                api.call("getMe")
            self.assertNotIn(self.token, str(err.exception))
            self.assertTrue(err.exception.__suppress_context__)
        error = HTTPError(api.base, 429, "rate limited", {}, io.BytesIO(b'{"parameters": {"retry_after": 15}}'))
        with patch.object(api.opener, "open", side_effect=error):
            with self.assertRaises(bot.TelegramError) as err:
                api.call("getMe")
            self.assertEqual((err.exception.code, err.exception.retry_after), (429, 15))
            self.assertNotIn(self.token, str(err.exception))

    def test_pairing_ignores_groups_and_wrong_code(self):
        code = secrets.token_urlsafe(12)

        class PairingAPI:
            def call(self, method):
                return {"username": "fixture_bot"}

            def updates(self, offset, timeout):
                return [fake_update(1, 202, f"/pair {code}", "group"),
                        fake_update(2, 202, "/pair неверный-код"),
                        fake_update(3, 101, f"/pair {code}")]

        with patch.object(bot.secrets, "token_urlsafe", return_value=code), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bot.pair(PairingAPI()), (101, 4))

    def test_poll_only_answers_owner_and_saves_offset(self):
        bot.save(bot.CONFIG, json.dumps({"token": self.token, "owner_id": 101, "offset": 4}))
        self.assertEqual(stat.S_IMODE(bot.CONFIG.stat().st_mode), 0o600)
        expected = "Синтетический статус"
        sent = []

        class FakeTelegram:
            def __init__(self, token):
                pass

            def updates(self, offset):
                if offset == 4:
                    return [fake_update(4, 202, "/status"),
                            fake_update(5, 101, "/ping", "group"),
                            fake_update(6, 101, "/ping"),
                            fake_update(7, 101, "/status")]
                raise KeyboardInterrupt

            def send(self, *args):
                sent.append(args)

        logger = logging.getLogger("ag216-telegram")
        try:
            with patch.object(bot, "Telegram", FakeTelegram), patch.object(bot, "status_text", return_value=expected):
                with self.assertRaises(KeyboardInterrupt):
                    bot.run()
        finally:
            for handler in list(logger.handlers):
                logger.removeHandler(handler)
                handler.close()
        self.assertEqual(sent, [(101, "Android TV Server на связи."), (101, expected)])
        self.assertEqual((self.root / "offset").read_text(), "8")
        self.assertNotIn(self.token, (self.root / "bot.log").read_text())

    def test_status_uses_metrics_without_log_lines(self):
        paths = bot.PREFIX / "bin"
        paths.mkdir(parents=True)
        (paths / "bash").symlink_to("/bin/bash")
        bot.STATUS_SCRIPT.write_text("printf 'CPU: 12%%\\nRAM: 512 МиБ\\nСтрока журнала\\n'\n")
        response = bot.response_for("/status")
        self.assertIn("CPU: 12%", response)
        self.assertIn("RAM: 512", response)
        self.assertNotIn("Строка журнала", response)
        self.assertIsNone(bot.response_for("/unknown"))


if __name__ == "__main__":
    unittest.main()
