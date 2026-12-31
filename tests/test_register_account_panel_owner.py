"""Saeed 2026-12-31: «ثبت حساب» must work on a correct panel.

Root cause: Bot API Message.reply_to_message is never nested, so
the panel inside the player's reply has no reply chain and the
old ownership check always rejected. Ownership now comes from
the mapping recorded when the bank panel is directly seen
(_observe_bank_panel -> db.bank_panel_owners, persistent in
Postgres across restarts). Full-path audit cases: all command
variants, old/unknown panel, other player's panel, fake bank
bot, stale BANK_BOT_USERNAME, account formats, duplicate
registration.
"""
import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

HAS_DEPS = all(importlib.util.find_spec(m)
               for m in ("telegram", "asyncpg", "redis", "dotenv"))

PLAYER_ID = 111
CHAT_ID = -1005798860911
PANEL_TEXT = ("بانک میویی\nشماره حساب : 100030009000\n"
              "به نام : Mmd\nموجودی حساب : 5,518,037")


def _user(uid=PLAYER_ID, is_bot=False, username=None,
          first_name=None, last_name=None):
    return SimpleNamespace(id=uid, is_bot=is_bot, username=username,
                           first_name=first_name, last_name=last_name)


def _panel(message_id=555, sender=None, reply_from=None,
           text=PANEL_TEXT):
    return SimpleNamespace(
        message_id=message_id, chat_id=CHAT_ID,
        from_user=sender or _user(999, True, "MeowieQIVBot"),
        reply_to_message=(
            SimpleNamespace(from_user=reply_from)
            if reply_from is not None else None),
        text=text, caption=None)


@unittest.skipUnless(HAS_DEPS, "deps not installed")
class ObserveBankPanel(unittest.IsolatedAsyncioTestCase):
    async def _observe(self, msg):
        from app import handlers
        record = AsyncMock()
        update = SimpleNamespace(effective_message=msg)
        with patch.object(handlers.db, "record_bank_panel_owner",
                          record):
            await handlers._observe_bank_panel(update, None)
        return record

    async def test_seen_panel_records_owner(self):
        record = await self._observe(_panel(reply_from=_user()))
        record.assert_awaited_once_with(CHAT_ID, 555, PLAYER_ID)

    async def test_fake_bank_bot_records_nothing(self):
        record = await self._observe(_panel(
            sender=_user(888, True, "SomeOtherBot"),
            reply_from=_user()))
        record.assert_not_awaited()

    async def test_panel_without_player_reply_records_nothing(self):
        record = await self._observe(_panel(reply_from=None))
        record.assert_not_awaited()

    async def test_panel_in_other_chat_records_nothing(self):
        panel = _panel(reply_from=_user())
        panel.chat_id = -1003884978618  # old group, not allowed
        record = await self._observe(panel)
        record.assert_not_awaited()


@unittest.skipUnless(HAS_DEPS, "deps not installed")
class RegisterViaRecordedOwner(unittest.IsolatedAsyncioTestCase):
    async def _run(self, replied, owner=None, set_result=True,
                   sender=None):
        from app import handlers
        msg = SimpleNamespace(
            reply_to_message=replied, chat_id=CHAT_ID,
            from_user=sender or _user(first_name="SomeoneElse"),
            reply_text=AsyncMock())
        set_account = AsyncMock(return_value=set_result)
        self.record_owner = AsyncMock()
        with patch.object(handlers, "_allowed_chat",
                          return_value=True), \
                patch.object(handlers, "_ensure_user",
                             AsyncMock(return_value={
                                 "telegram_id": PLAYER_ID,
                                 "username": None,
                                 "first_name": "SomeoneElse"})), \
                patch.object(handlers.db, "set_bank_account",
                             set_account), \
                patch.object(handlers.db, "record_bank_panel_owner",
                             self.record_owner), \
                patch.object(handlers.db, "bank_panel_owner",
                             AsyncMock(return_value=owner)):
            await handlers.register_account_cmd(
                SimpleNamespace(message=msg), None)
        return msg.reply_text.await_args.args[0], set_account

    async def test_no_nested_chain_but_recorded_owner_registers(self):
        # The real Bot API shape: panel reply_to_message is None.
        text, set_account = await self._run(
            _panel(reply_from=None), owner=PLAYER_ID)
        set_account.assert_awaited_once_with(
            PLAYER_ID, "100030009000")
        self.assertIn("ثبت شد", text)

    async def test_other_players_panel_rejected(self):
        text, set_account = await self._run(
            _panel(reply_from=None), owner=222)
        set_account.assert_not_awaited()
        self.assertIn("ریپلای به پیام خودت نیست", text)

    async def test_unknown_panel_name_mismatch_rejected(self):
        # No recorded owner and the «به نام» line (Mmd) does not
        # match this player: still rejected, nothing registered.
        text, set_account = await self._run(
            _panel(reply_from=None), owner=None)
        set_account.assert_not_awaited()
        self.assertIn("نام داخل این پنل", text)
        self.assertIn("بانک میویی", text)

    async def test_unknown_panel_name_fallback_registers(self):
        # Bot never saw the panel arrive (privacy/bot-to-bot), so
        # no owner mapping; panel name matches the player exactly.
        text, set_account = await self._run(
            _panel(reply_from=None), owner=None,
            sender=_user(first_name="Mmd"))
        set_account.assert_awaited_once_with(
            PLAYER_ID, "100030009000")
        self.assertIn("ثبت شد", text)
        self.record_owner.assert_awaited_once_with(
            CHAT_ID, 555, PLAYER_ID)

    async def test_unknown_panel_username_fallback_registers(self):
        text, set_account = await self._run(
            _panel(reply_from=None), owner=None,
            sender=_user(username="mmd"))
        set_account.assert_awaited_once_with(
            PLAYER_ID, "100030009000")
        self.assertIn("ثبت شد", text)

    async def test_fallback_fake_bank_bot_rejected(self):
        text, set_account = await self._run(
            _panel(reply_from=None,
                   sender=_user(888, True, "SomeOtherBot")),
            owner=None, sender=_user(first_name="Mmd"))
        set_account.assert_not_awaited()
        self.assertIn("بات بانک مجاز نیست", text)

    async def test_fallback_account_of_another_player_rejected(self):
        text, _ = await self._run(
            _panel(reply_from=None), owner=None, set_result=False,
            sender=_user(first_name="Mmd"))
        self.assertIn("قبلاً برای یه بازیکن دیگه ثبت شده", text)

    async def test_recorded_other_owner_not_rescued_by_name(self):
        # Mapping says the panel belongs to 222; even a matching
        # name must not override recorded ownership.
        text, set_account = await self._run(
            _panel(reply_from=None), owner=222,
            sender=_user(first_name="Mmd"))
        set_account.assert_not_awaited()
        self.assertIn("ریپلای به پیام خودت نیست", text)

    async def test_duplicate_registration_same_player_ok(self):
        for _ in range(2):
            text, set_account = await self._run(
                _panel(reply_from=None), owner=PLAYER_ID)
            self.assertIn("ثبت شد", text)

    async def test_account_of_another_player_rejected(self):
        text, _ = await self._run(
            _panel(reply_from=None), owner=PLAYER_ID,
            set_result=False)
        self.assertIn("قبلاً برای یه بازیکن دیگه ثبت شده", text)


@unittest.skipUnless(HAS_DEPS, "deps not installed")
class RegisterAuditBits(unittest.TestCase):
    def test_all_command_variants_route(self):
        from app import handlers
        for cmd in ("ثبت حساب", "ثبت حساب میویی", "ثبت کارت",
                    "ثبت کارت میویی", "ثبت  حساب", "ثبت‌حساب",
                    "ثبت حساب ميويي", " ثبت کارت میویی."):
            self.assertTrue(
                handlers._is_register_account_command(cmd), cmd)
        for cmd in ("ثبت", "حساب", "ثبت حساب من", "بانک میویی"):
            self.assertFalse(
                handlers._is_register_account_command(cmd), cmd)

    def test_stale_env_username_does_not_blind_whitelist(self):
        from app import handlers
        fake = SimpleNamespace(
            bank_bot_username="WrongBot",
            bank_bot_usernames=frozenset({"meowieqivbot"}),
            bank_account_number="445566778899")
        with patch.object(handlers, "settings", fake):
            self.assertTrue(handlers._is_bank_bot(
                _user(999, True, "MeowieQIVBot")))
            self.assertTrue(handlers._is_bank_bot(
                _user(998, True, "WrongBot")))
            self.assertFalse(handlers._is_bank_bot(
                _user(997, True, "SomeOtherBot")))

    def test_account_formats(self):
        from app import handlers
        cases = [
            ("شماره حساب : 100030009000", "100030009000"),
            ("شماره حساب : ۱۰۰۰۳۰۰۰۹۰۰۰", "100030009000"),
            ("شماره کارت : 1000 3000 9000", "100030009000"),
            ("شماره حساب : 1000-3000-9000", "100030009000"),
            # Balance amount must not beat the numbered line.
            ("موجودی حساب : 12345678901234\n"
             "شماره حساب : 100030009000", "100030009000"),
            (PANEL_TEXT, "100030009000"),
        ]
        for text, expected in cases:
            self.assertEqual(
                handlers._account_from_panel(text), expected, text)


if __name__ == "__main__":
    unittest.main()
