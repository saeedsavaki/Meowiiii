"""Core money/command rules tests (Saeed, 2026-12-14).

Run: python -m unittest discover -s tests -v
No Telegram/DB/env needed: app.rules and app.wheel are dependency-free.
"""
import unittest

from app import rules
from app.wheel import decide_winner, decode_slot, score_for_value


class PayoutSplit(unittest.TestCase):
    def test_10m_pot_90_10(self):
        self.assertEqual(rules.payout_split(10_000_000, 10, 1),
                         (9_000_000, 1_000_000))

    def test_reference_game(self):
        # entry 6,892,335 x2 -> pot 13,784,670
        self.assertEqual(rules.payout_split(13_784_670, 10, 1),
                         (12_406_203, 1_378_467))

    def test_2v2_winners_split_and_nothing_vanishes(self):
        each, commission = rules.payout_split(20_000_001, 10, 2)
        self.assertEqual(each * 2 + commission, 20_000_001)

    def test_no_winner_rejected(self):
        with self.assertRaises(ValueError):
            rules.payout_split(100, 10, 0)


class Fees(unittest.TestCase):
    def test_transfer_fee_rounds_up_never_zero(self):
        self.assertEqual(rules.transfer_fee(1, 10), 1)
        self.assertEqual(rules.transfer_fee(10, 10), 1)
        self.assertEqual(rules.transfer_fee(11, 10), 2)
        self.assertEqual(rules.transfer_fee(10_000_000, 10), 1_000_000)
        self.assertEqual(rules.transfer_fee(100, 0), 0)

    def test_withdraw_fee_fixed_and_percent(self):
        # Fixed at 250,000 everywhere (Saeed, 2026-12-17): any
        # stored/env/admin value is ignored.
        self.assertEqual(rules.withdraw_fee_amount("250000", 5_000_000), 250_000)
        self.assertEqual(rules.withdraw_fee_amount("1%", 5_000_000), 250_000)
        self.assertEqual(rules.withdraw_fee_amount(None, 5_000_000), 250_000)
        self.assertEqual(rules.withdraw_fee_amount("junk", 5_000_000), 250_000)
        self.assertEqual(rules.withdraw_fee_amount("99999999", 5_000_000), 250_000)
        self.assertEqual(rules.withdraw_fee_amount(None, 100_000), 100_000)


class TableCommand(unittest.TestCase):
    def test_exact_triggers(self):
        for text in ("قمار", "کازینو", "قمار 5000000", "قمار همه", "کازینو 10م"):
            self.assertTrue(rules.is_table_command(text), text)

    def test_lookalike_words_are_not_commands(self):
        for text in ("قمارباز", "کازینویی", "قمارباز خوبیه", "", "موجودی"):
            self.assertFalse(rules.is_table_command(text), text)


RECEIPT = """✅ تراکنش موفقیت آمیز بود
مبلغ کارت به کارت: 20,000,000
حساب مقصد: 445566778899
نام فرستنده: سعید
حساب مبدا: 123456789012
"""


class DepositReceipt(unittest.TestCase):
    def test_amount_and_payer(self):
        self.assertEqual(
            rules.deposit_receipt_amount(RECEIPT, "445566778899"), 20_000_000)
        payer = rules.deposit_receipt_payer(RECEIPT, "445566778899")
        self.assertEqual(payer.get("account"), "123456789012")
        self.assertEqual(payer.get("name"), "سعید")

    def test_wrong_destination_rejected(self):
        self.assertIsNone(rules.deposit_receipt_amount(RECEIPT, "999999999999"))

    def test_own_deposit_guide_is_not_a_receipt(self):
        # 2026-12-18 exploit: replying anything («میو بانک») to our
        # own deposit-guide panel credited 5,000,000 free — the
        # guide quotes the intermediary, «تراکنش موفقیت آمیز بود»
        # and «حداقل واریز 5,000,000 … کمتر از مبلغ…».
        guide = (
            "🪙 خزانه | شارژ میو پوینت\n"
            "💳 شماره حساب واسطه: 445566778899\n"
            "👤 به نام: Mmd mehdi\n"
            "💰 حداقل واریز 5,000,000 میو پوینته؛ کمتر از مبلغ "
            "واریز نکنید.\n"
            "3️⃣ مبلغ و شماره حساب واسطه رو با هم بفرست، برای مثال:\n"
            "5m 445566778899\n"
            "4️⃣ اطلاعات رو بررسی کن و واریز رو تایید کن تا "
            "«تراکنش موفقیت آمیز بود» بیاد.\n"
            "5️⃣ دوباره بنویس: بانک میویی و روی «تراکنش های اخیر» بزن.\n"
            "❗ اگه شارژ نشدی ریپلای بزن و بنویس: ثبت تراکنش 5m")
        self.assertIsNone(
            rules.deposit_receipt_amount(guide, "445566778899"))
        self.assertEqual(
            rules.deposit_transactions_entries(guide, "445566778899"),
            [])

    def test_destination_is_never_the_payer(self):
        payer = rules.deposit_receipt_payer(
            "حساب مقصد: 445566778899", "445566778899")
        self.assertNotEqual(payer.get("account"), "445566778899")


class Wheel(unittest.TestCase):
    def test_decode_and_score(self):
        self.assertEqual(decode_slot(1), ("BAR", "BAR", "BAR"))
        self.assertEqual(decode_slot(64), ("7️⃣", "7️⃣", "7️⃣"))
        self.assertEqual(score_for_value(57), 57)
        with self.assertRaises(ValueError):
            decode_slot(65)

    def test_winner_and_tie(self):
        players = [{"user_id": 1, "total_score": 10, "team": 1},
                   {"user_id": 2, "total_score": 20, "team": 2}]
        self.assertEqual([p["user_id"] for p in decide_winner(players, "2")], [2])
        players[0]["total_score"] = 20
        self.assertEqual(len(decide_winner(players, "2")), 2)  # tie -> refund

    def test_2v2_team_scores(self):
        players = [{"user_id": 1, "total_score": 10, "team": 1},
                   {"user_id": 2, "total_score": 10, "team": 1},
                   {"user_id": 3, "total_score": 5, "team": 2},
                   {"user_id": 4, "total_score": 5, "team": 2}]
        self.assertEqual(
            [p["user_id"] for p in decide_winner(players, "2v2")], [1, 2])


if __name__ == "__main__":
    unittest.main()
