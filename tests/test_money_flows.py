"""Offline money-flow tests with mocked DB/Redis/Telegram objects.

Run: python -m unittest discover -s tests -v
Skipped automatically when telegram/asyncpg are not installed
(tests/test_core.py stays dependency-free either way).
"""
import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

HAS_DEPS = all(importlib.util.find_spec(m) for m in
               ("telegram", "asyncpg", "redis", "dotenv"))


@unittest.skipUnless(HAS_DEPS, "telegram/asyncpg not installed")
class ParseCoinAmount(unittest.TestCase):
    def test_shorthands(self):
        from app.handlers import _parse_coin_amount
        cases = {"10m": 10_000_000, "10م": 10_000_000, "۱۰م": 10_000_000,
                 "1.5م": 1_500_000, "5000k": 5_000_000,
                 "5000هزار": 5_000_000, "10میلیون": 10_000_000,
                 "5,000,000": 5_000_000, "5000000": 5_000_000}
        for raw, want in cases.items():
            self.assertEqual(_parse_coin_amount(raw), want, raw)

    def test_rejects_non_amounts(self):
        from app.handlers import _parse_coin_amount
        for raw in ("0", "-5", "1.2345k", "abc", "", "10x"):
            self.assertIsNone(_parse_coin_amount(raw), raw)


@unittest.skipUnless(HAS_DEPS, "telegram/asyncpg not installed")
class ReceiptPayer(unittest.TestCase):
    RECEIPT = ("✅ تراکنش موفقیت آمیز بود\n"
               "مبلغ کارت به کارت: 20,000,000\n"
               "حساب مقصد: 445566778899\n"
               "نام فرستنده: سعید\n"
               "حساب مبدا: 123456789012\n")

    def test_payer_matches_by_account_or_name(self):
        from app.handlers import _receipt_payer_matches
        by_account = {"telegram_id": 1, "username": None,
                      "first_name": "x", "bank_account": "123456789012"}
        by_name = {"telegram_id": 2, "username": None,
                   "first_name": "سعید", "bank_account": None}
        self.assertTrue(_receipt_payer_matches(self.RECEIPT, by_account))
        # 2026-12-18 second audit: receipt shows the payer ACCOUNT,
        # so a name-only match (rename spoof) must not claim it.
        self.assertFalse(_receipt_payer_matches(self.RECEIPT, by_name))

    def test_stranger_cannot_claim(self):
        from app.handlers import _receipt_payer_matches
        stranger = {"telegram_id": 3, "username": "other",
                    "first_name": "علی", "bank_account": "999999999999"}
        self.assertFalse(_receipt_payer_matches(self.RECEIPT, stranger))

    def test_receipt_without_payer_identity_is_not_proof(self):
        from app.handlers import _receipt_payer_matches
        receipt = ("✅ تراکنش موفقیت آمیز بود\n"
                   "مبلغ کارت به کارت: 20,000,000\n"
                   "حساب مقصد: 445566778899\n")
        user = {"telegram_id": 3, "username": None,
                "first_name": "علی", "bank_account": None}
        # Final audit: no payer identity = ambiguous proof, never
        # first-claimer auto-credit (manual owner approval instead).
        self.assertFalse(_receipt_payer_matches(receipt, user))


@unittest.skipUnless(HAS_DEPS, "telegram/asyncpg not installed")
class FinishTableOnce(unittest.IsolatedAsyncioTestCase):
    async def test_second_finish_pays_nobody(self):
        from app import db, services
        players = [{"user_id": 1, "team": 1, "total_score": 57, "rounds": [{}]},
                   {"user_id": 2, "team": 2, "total_score": 25, "rounds": [{}]}]
        table = {"id": "t1", "mode": "2", "prize": 13_784_670}
        with patch.object(db, "get_players", AsyncMock(return_value=players)), \
             patch.object(db, "finish_table_atomic",
                          AsyncMock(side_effect=[True, False])) as pay:
            first = await services.finish_table(table)
            second = await services.finish_table(table)
        self.assertEqual(first[1:], (12_406_203, 1_378_467))
        self.assertIsNone(second)
        # winner ids, amount_each, commission, owner — exactly the
        # 90/10 split, commission routed to the owner.
        args = pay.call_args_list[0].args
        self.assertEqual(args[1], [1])
        self.assertEqual(args[2] + args[3], 13_784_670)


@unittest.skipUnless(HAS_DEPS, "telegram/asyncpg not installed")
class WithdrawReply(unittest.IsolatedAsyncioTestCase):
    async def test_withdraw_unpacks_fee_and_alerts_owner(self):
        """Regression: withdraw_deduct returns a 3-tuple; the handler
        once unpacked 2 values and crashed AFTER deducting."""
        from app import db, handlers
        user = {"telegram_id": 42, "username": "p", "first_name": "بازیکن",
                "balance": 20_000_000, "bank_account": "123456789012"}
        msg = SimpleNamespace(
            text="5000000", chat_id=-1001,
            reply_to_message=SimpleNamespace(message_id=77),
            reply_text=AsyncMock())
        update = SimpleNamespace(
            message=msg,
            effective_user=SimpleNamespace(id=42),
            effective_chat=SimpleNamespace(id=-1001))
        context = SimpleNamespace(
            bot=SimpleNamespace(send_message=AsyncMock(),
                                edit_message_text=AsyncMock()))
        fake_redis = SimpleNamespace(
            get=AsyncMock(return_value='{"panel_message_id": 77}'),
            getdel=AsyncMock(return_value='{"panel_message_id": 77}'),
            delete=AsyncMock(), set=AsyncMock())
        with patch.object(handlers, "_ensure_user",
                          AsyncMock(return_value=user)), \
             patch.object(handlers.rds, "get_redis",
                          return_value=fake_redis), \
             patch.object(db, "withdraw_deduct",
                          AsyncMock(return_value=(15_000_000, 3, 250_000))):
            handled = await handlers._bank_withdraw_reply(update, context)
        self.assertTrue(handled)
        # Saeed 2026-12-18: confirmation edits the main withdraw
        # panel (message 77) in place — no separate reply panel.
        # It shows sequential number #3.
        edit = context.bot.edit_message_text.call_args
        self.assertEqual(edit.kwargs["message_id"], 77)
        self.assertIn("#3", edit.kwargs["text"])
        msg.reply_text.assert_not_called()
        # Owner alert: net payable = 5,000,000 - 250,000 fee.
        note = context.bot.send_message.call_args.kwargs["text"]
        self.assertIn("4,750,000", note)
        self.assertIn("123456789012", note)


if __name__ == "__main__":
    unittest.main()
