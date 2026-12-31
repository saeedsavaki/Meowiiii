"""Saeed 2026-12-31: «ثبت حساب» diagnostic patch.

Each rejected condition in register_account_cmd must give its own
user message and log reason (no full account number in the log),
without changing the security behaviour: only a real bank-bot
panel replying to this player, with a readable account number,
registers.
"""
import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

HAS_DEPS = all(importlib.util.find_spec(m)
               for m in ("telegram", "asyncpg", "redis", "dotenv"))

PLAYER_ID = 111
PANEL_TEXT = "بانک میویی\nشماره حساب : 100030009000\nبه نام : Mmd"


def _user(uid=PLAYER_ID, is_bot=False, username=None,
          first_name=None, last_name=None):
    return SimpleNamespace(id=uid, is_bot=is_bot, username=username,
                           first_name=first_name, last_name=last_name)


def _panel(sender=None, reply_from=None, text=PANEL_TEXT):
    return SimpleNamespace(
        from_user=sender or _user(999, True, "MeowieQIVBot"),
        reply_to_message=(
            SimpleNamespace(from_user=reply_from)
            if reply_from is not None else None),
        text=text, caption=None)


@unittest.skipUnless(HAS_DEPS, "deps not installed")
class RegisterAccountDiagnostics(unittest.IsolatedAsyncioTestCase):
    async def _run(self, replied, owner=None):
        from app import handlers
        msg = SimpleNamespace(
            reply_to_message=replied, chat_id=-1005798860911,
            from_user=_user(first_name="SomeoneElse"),
            reply_text=AsyncMock())
        update = SimpleNamespace(message=msg)
        set_account = AsyncMock(return_value=True)
        with patch.object(handlers, "_allowed_chat", return_value=True), \
                patch.object(handlers, "_ensure_user",
                             AsyncMock(return_value={
                                 "telegram_id": PLAYER_ID})), \
                patch.object(handlers.db, "set_bank_account",
                             set_account), \
                patch.object(handlers.db, "bank_panel_owner",
                             AsyncMock(return_value=owner)), \
                self.assertLogs("meowie-bot-casino",
                                level="WARNING") as logs:
            await handlers.register_account_cmd(update, None)
        text = msg.reply_text.await_args.args[0]
        return text, "\n".join(logs.output), set_account

    async def test_no_reply(self):
        text, log, set_account = await self._run(None)
        self.assertIn("ریپلای روی پنل بانک نیست", text)
        self.assertIn("reason=no_reply", log)
        set_account.assert_not_awaited()

    async def test_panel_sender_not_bank_bot(self):
        from app import handlers
        panel = _panel(sender=_user(888, True, "SomeOtherBot"),
                       reply_from=_user())
        fake = SimpleNamespace(
            bank_bot_username="MeowieQIVBot",
            bank_bot_usernames=frozenset({"meowieqivbot"}),
            bank_account_number="445566778899")
        with patch.object(handlers, "settings", fake):
            text, log, set_account = await self._run(panel)
        self.assertIn("بات بانک مجاز نیست", text)
        self.assertIn("@SomeOtherBot", text)
        self.assertIn("reason=panel_sender_not_bank_bot", log)
        self.assertIn("seen_username=SomeOtherBot", log)
        self.assertIn("bank_bot_username_set=True", log)
        set_account.assert_not_awaited()

    async def test_panel_not_reply_to_player(self):
        panel = _panel(reply_from=_user(222))  # another player
        panel.message_id = 555
        text, log, set_account = await self._run(panel, owner=222)
        self.assertIn("ریپلای به پیام خودت نیست", text)
        self.assertIn("reason=panel_not_reply_to_player", log)
        self.assertIn("panel_reply_matches_player=False", log)
        set_account.assert_not_awaited()

    async def test_panel_without_reply_chain(self):
        # Bot API never nests reply_to_message: a chain-less panel
        # with no recorded owner falls back to the panel name;
        # a non-matching name rejects with its own reason.
        panel = _panel(reply_from=None)
        panel.message_id = 555
        text, log, set_account = await self._run(panel)
        self.assertIn("نام داخل این پنل", text)
        self.assertIn("reason=panel_name_mismatch", log)
        self.assertIn("panel_reply_present=False", log)
        set_account.assert_not_awaited()

    async def test_account_not_in_panel(self):
        panel = _panel(reply_from=_user(),
                       text="بانک میویی\nشماره حساب : 123\nبه نام : Mmd")
        text, log, set_account = await self._run(panel)
        self.assertIn("از متن پنل بانک پیدا نکردم", text)
        self.assertIn("reason=account_not_in_panel", log)
        self.assertIn("panel_text_len=", log)
        set_account.assert_not_awaited()

    async def test_valid_panel_still_registers(self):
        from app import handlers
        msg = SimpleNamespace(reply_to_message=_panel(
                                  reply_from=_user()),
                              chat_id=-1005798860911,
                              reply_text=AsyncMock())
        set_account = AsyncMock(return_value=True)
        with patch.object(handlers, "_allowed_chat", return_value=True), \
                patch.object(handlers, "_ensure_user",
                             AsyncMock(return_value={
                                 "telegram_id": PLAYER_ID})), \
                patch.object(handlers.db, "set_bank_account",
                             set_account):
            await handlers.register_account_cmd(
                SimpleNamespace(message=msg), None)
        set_account.assert_awaited_once_with(PLAYER_ID, "100030009000")
        self.assertIn("ثبت شد", msg.reply_text.await_args.args[0])


if __name__ == "__main__":
    unittest.main()
