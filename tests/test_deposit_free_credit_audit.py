"""Free-credit audit 2026-12-18 (Saeed: «به هیچ وجه یه بازیکن
الکی شارژ نشه»). Holes closed:
1. Receipt claims accepted ANY bot (BANK_BOT_USERNAME empty) and
   the any-reply claim ran before the allowed-chat gate — a fake
   receipt bot in any group could mint balance.
2. «تراکنش‌های اخیر» entries only needed the intermediary account
   somewhere in the panel — a transfer to the player's own alt
   listed above an old intermediary transfer credited in full.
3. Intent claim did not check the entry's source account.
4. «ثبت حساب» accepted any replied message and an account number
   could be registered by two players (deposit-panel theft).
"""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import rules  # noqa: E402

PANEL_ALT_FIRST = """💳 شماره حساب : 334455667788
🧾 تراکنش های اخیر
📤 کارت به کارت میویی
┘─ 💳 شماره حساب مقصد : 999988887777
┘─ 💰 مبلغ انتقال یافته : 100,000,000 🪙
┘─ 📅 تاریخ : 24 آذر 1405 , 01:10
📤 کارت به کارت میویی
┘─ 💳 شماره حساب مقصد : 445566778899
┘─ 👤 به نام : Mmd mehdi
┘─ 💰 مبلغ انتقال یافته : 5,000,000 🪙
┘─ 📅 تاریخ : 24 آذر 1405 , 01:04"""


class EntriesDestination(unittest.TestCase):
    def test_alt_account_transfer_never_credits(self):
        entries = rules.deposit_transactions_entries(
            PANEL_ALT_FIRST, "445566778899")
        self.assertEqual([e["amount"] for e in entries], [5_000_000])

    def test_incoming_transfer_never_credits(self):
        panel = PANEL_ALT_FIRST.replace("📤 کارت", "📥 کارت", 1).replace(
            "999988887777", "445566778899")
        entries = rules.deposit_transactions_entries(
            panel, "445566778899")
        self.assertEqual([e["amount"] for e in entries], [5_000_000])


class Wiring(unittest.TestCase):
    def test_bank_bot_whitelist_everywhere(self):
        src = (ROOT / "app/handlers.py").read_text()
        self.assertIn("def _is_bank_bot", src)
        # auto-charge, any-reply claim, ثبت تراکنش, forwarded panel,
        # ثبت حساب panel
        self.assertGreaterEqual(src.count("_is_bank_bot("), 6)
        self.assertIn("if not _allowed_chat(update):\n        return False\n    receipt = msg.reply_to_message", src)

    def test_intent_source_and_unique_account(self):
        src = (ROOT / "app/handlers.py").read_text()
        self.assertIn("این تراکنش از حساب ثبت‌شده تو نیست", src)
        db = (ROOT / "app/db.py").read_text()
        self.assertIn("bank_account:{account}", db)


if __name__ == "__main__":
    unittest.main()
