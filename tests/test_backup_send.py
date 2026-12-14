"""Owner-PV backup auto-send tests (Saeed, 2026-12-14).

Offline mocks only: no Telegram, no DB. Skipped automatically when
telegram/asyncpg are not installed.
"""
import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

HAS_DEPS = all(importlib.util.find_spec(m) for m in
               ("telegram", "asyncpg", "redis", "dotenv"))

OWNER = 5842574486


@unittest.skipUnless(HAS_DEPS, "telegram/asyncpg not installed")
class BackupSendToOwner(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "meowie-backup-20261214-180000.json.gz"
        self.path.write_bytes(b"fake-backup")
        self.bot = SimpleNamespace(send_document=AsyncMock(),
                                   send_message=AsyncMock())
        self.context = SimpleNamespace(bot=self.bot)
        self.settings = SimpleNamespace(backup_send_to_telegram=True,
                                        owner_id=OWNER)

    def tearDown(self):
        self.tmp.cleanup()

    async def _run(self, run_backup):
        from app import main
        with patch.object(main, "settings", self.settings), \
                patch.object(main.backup, "run_backup", run_backup):
            await main.backup_job(self.context)

    async def test_sends_document_to_owner_only(self):
        await self._run(AsyncMock(return_value=self.path))
        self.bot.send_document.assert_awaited_once()
        kwargs = self.bot.send_document.await_args.kwargs
        self.assertEqual(kwargs["chat_id"], OWNER)
        self.assertEqual(kwargs["filename"], self.path.name)
        self.assertIn(self.path.name, kwargs["caption"])
        self.bot.send_message.assert_not_awaited()
        self.assertTrue(self.path.exists())  # local backup kept

    async def test_oversize_sends_warning_not_document(self):
        from app import main
        with patch.object(main, "BACKUP_TELEGRAM_LIMIT", 4):
            await self._run(AsyncMock(return_value=self.path))
        self.bot.send_document.assert_not_awaited()
        self.bot.send_message.assert_awaited_once()
        kwargs = self.bot.send_message.await_args.kwargs
        self.assertEqual(kwargs["chat_id"], OWNER)
        self.assertIn("۵۰ مگابایت", kwargs["text"])
        self.assertTrue(self.path.exists())

    async def test_send_failure_warns_owner_and_never_raises(self):
        self.bot.send_document.side_effect = RuntimeError("telegram down")
        await self._run(AsyncMock(return_value=self.path))  # no raise
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(
            self.bot.send_message.await_args.kwargs["chat_id"], OWNER)
        self.assertTrue(self.path.exists())  # local backup kept

    async def test_backup_failure_warns_owner_and_never_raises(self):
        await self._run(AsyncMock(side_effect=RuntimeError("db down")))
        self.bot.send_document.assert_not_awaited()
        self.bot.send_message.assert_awaited_once()

    async def test_toggle_off_sends_nothing(self):
        self.settings.backup_send_to_telegram = False
        await self._run(AsyncMock(return_value=self.path))
        self.bot.send_document.assert_not_awaited()
        self.bot.send_message.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
