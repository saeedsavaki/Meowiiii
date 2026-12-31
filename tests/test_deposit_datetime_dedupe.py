"""Deposit dedupe by the transfer's own date+time (Saeed, 2026-12-15).

The «تراکنش‌های اخیر» panel can be reposted in a new message; the
per-message claim guard alone would credit the same transfer again.
The entry parser must read amount + date/time + source account, and
db.claim_deposit must store a unique tx_key.
"""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import rules  # noqa: E402

PANEL = """🐱 بانک میویی 🏦
💳 شماره حساب : 334455667788
👤 به نام : ســعید ســاواکی
💰 موجودی حساب : 22,650,287 🪙
🧾 تراکنش های اخیر
〰️〰️〰️〰️〰️〰️〰️
📤 کارت به کارت میویی
┘─ 💳 شماره حساب مقصد : 445566778899
┘─ 👤 به نام : Mmd mehdi
┘─ 💰 مبلغ انتقال یافته : 5,000,000 🪙
┘─ 📅 تاریخ : 24 آذر 1405 , 01:10
📤 کارت به کارت میویی
┘─ 💳 شماره حساب مقصد : 445566778899
┘─ 💰 مبلغ انتقال یافته : 9,000,000 🪙
┘─ 📅 تاریخ : 24 آذر 1405 , 01:04"""


class EntryParser(unittest.TestCase):
    def test_latest_entry_with_datetime_and_source(self):
        entry = rules.deposit_transactions_entry(PANEL, "445566778899")
        self.assertEqual(entry["amount"], 5_000_000)
        self.assertEqual(entry["occurred_at"], "24 آذر 1405 01:10")
        self.assertEqual(entry["source_account"], "334455667788")

    def test_amount_wrapper_unchanged(self):
        self.assertEqual(
            rules.deposit_transactions_amount(PANEL, "445566778899"),
            5_000_000)

    def test_persian_digits_datetime(self):
        self.assertEqual(
            rules.deposit_datetime_text("تاریخ : ۲۴ آذر ۱۴۰۵ , ۰۱:۱۰"),
            "24 آذر 1405 01:10")

    def test_two_identical_same_minute_entries_both_listed(self):
        block = ("📤 کارت به کارت میویی\n"
                 "┘─ 💳 شماره حساب مقصد : 445566778899\n"
                 "┘─ 💰 مبلغ انتقال یافته : 5,000,000 🪙\n"
                 "┘─ 📅 تاریخ : 24 آذر 1405 , 01:10\n")
        panel = ("💳 شماره حساب : 334455667788\n🧾 تراکنش های اخیر\n"
                 + block + block)
        entries = rules.deposit_transactions_entries(panel, "445566778899")
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0], entries[1])

    def test_no_datetime_is_none(self):
        self.assertIsNone(rules.deposit_datetime_text("کارت به کارت موفق"))


class TxKeyWiring(unittest.TestCase):
    def test_db_unique_tx_key(self):
        db = (ROOT / "app/db.py").read_text()
        self.assertIn("idx_deposit_claims_tx_key", db)
        self.assertIn("tx_limit: int = 1", db)
        self.assertIn("pg_advisory_xact_lock", db)

    def test_handlers_pass_tx_key_everywhere(self):
        handlers = (ROOT / "app/handlers.py").read_text()
        self.assertIn("def _deposit_tx_identity", handlers)
        # Forward-only charging: forwarded panel claim + the two
        # «ثبت تراکنش» manual-request paths carry the identities.
        self.assertGreaterEqual(
            handlers.count("tx_keys=_deposit_tx_identities"), 3)


if __name__ == "__main__":
    unittest.main()
