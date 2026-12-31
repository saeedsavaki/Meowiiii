"""Second adversarial pass (Saeed 2026-12-18 «چک کن ببین دیگه سوراخی نیست»).

Holes closed here:
- transactions panel read as a receipt (first مبلغ line, bypassing
  per-entry destination check);
- intermediary on the SENDER side (withdrawal payout) read as deposit;
- destination account != intermediary overridden by spoofed
  «به نام: Mmd mehdi»;
- replying to another player's transactions panel / receipt /
  bank panel (source-account + panel-owner checks);
- payer name-only match when the receipt shows the payer account;
- tx_key claimer-specific fallback (second claimer credited again);
- forwarded panel with no source account;
- forwarded/inline dice keeping its old value;
- manual deposit approval owner-only.
"""
import pathlib
import unittest

from app import rules

ROOT = pathlib.Path(__file__).resolve().parent.parent
HANDLERS = (ROOT / "app/handlers.py").read_text()
DB = (ROOT / "app/db.py").read_text()
ACC = "445566778899"

PANEL = """💳 شماره حساب : 334455667788
🧾 تراکنش های اخیر
📤 کارت به کارت میویی
┘─ 💳 شماره حساب مقصد : 999988887777
┘─ 👤 به نام : Mmd mehdi
┘─ 💰 مبلغ انتقال یافته : 100,000,000 🪙
┘─ 📅 تاریخ : 24 آذر 1405 , 01:10
✅ موفق"""


class ReceiptParserDirection(unittest.TestCase):
    def test_panel_is_not_a_receipt(self):
        self.assertIsNone(rules.deposit_receipt_amount(PANEL, ACC))

    def test_alt_destination_with_spoofed_name_no_entry(self):
        self.assertEqual(rules.deposit_transactions_entries(PANEL, ACC), [])

    def test_sender_side_intermediary_is_not_deposit(self):
        receipt = ("✅ تراکنش موفقیت آمیز بود\n"
                   "مبلغ کارت به کارت: 20,000,000\n"
                   "حساب مبدا: 445566778899\n"
                   "نام فرستنده: Mmd mehdi\n")
        self.assertIsNone(rules.deposit_receipt_amount(receipt, ACC))

    def test_wrong_destination_overrides_name(self):
        receipt = ("✅ تراکنش موفقیت آمیز بود\n"
                   "مبلغ کارت به کارت: 20,000,000\n"
                   "شماره حساب مقصد: 999988887777\n"
                   "به نام: Mmd mehdi\n")
        self.assertIsNone(rules.deposit_receipt_amount(receipt, ACC))

    def test_real_receipt_still_parses(self):
        receipt = ("✅ تراکنش موفقیت آمیز بود\n"
                   "مبلغ کارت به کارت: 20,000,000\n"
                   "حساب مقصد: 445566778899\n"
                   "به نام: Mmd mehdi\n"
                   "حساب مبدا: 123456789012\n")
        self.assertEqual(rules.deposit_receipt_amount(receipt, ACC), 20_000_000)

    def test_real_panel_entry_still_parses(self):
        panel = PANEL.replace("999988887777", ACC)
        entries = rules.deposit_transactions_entries(panel, ACC)
        self.assertEqual([e["amount"] for e in entries], [100_000_000])
        self.assertEqual(entries[0]["source_account"], "334455667788")


class Wiring(unittest.TestCase):
    def test_panel_source_and_owner_checks_wired(self):
        self.assertIn("def _panel_source_ok", HANDLERS)
        self.assertIn("def _panel_owner_mismatch", HANDLERS)
        # Forward-only charging: source-owner check wraps the
        # one automatic credit path (forwarded panel).
        self.assertGreaterEqual(
            HANDLERS.count("_panel_source_ok("), 2)
        self.assertGreaterEqual(HANDLERS.count("_panel_owner_mismatch("), 2)

    def test_tx_key_no_claimer_fallback(self):
        self.assertNotIn('or str(telegram_id)\n    limit', HANDLERS)
        self.assertIn("return keys[0] if keys else (None, 1)", HANDLERS)

    def test_forwarded_panel_requires_source(self):
        self.assertIn("if not source:", HANDLERS)

    def test_forwarded_dice_rejected(self):
        self.assertIn('getattr(msg, "forward_origin", None)', HANDLERS)
        self.assertIn('getattr(msg, "via_bot", None)', HANDLERS)

    def test_manual_deposit_owner_only(self):
        seg = HANDLERS.split('data.startswith("admin:dep:")')[1][:900]
        self.assertIn("_is_owner(user_id)", seg)

    def test_intermediary_not_registrable(self):
        self.assertIn('account in (settings.bank_account_number, "445566778899")', DB)


if __name__ == "__main__":
    unittest.main()
