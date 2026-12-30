"""Withdraw prompt in same panel (Saeed, 2026-12-14 ~22:22 Tehran).

«برای برداشت از بانک پنل جدا باز میکنه / این رو بررسی کن» —
bank:withdraw must edit the bank panel in place, not send a new
message, and the amount reply targets that same panel id.
"""
import importlib.util
import pathlib
import unittest

HAS_DEPS = all(importlib.util.find_spec(m)
               for m in ("telegram", "asyncpg", "redis", "dotenv"))
HANDLERS = (pathlib.Path(__file__).resolve().parent.parent
            / "app" / "handlers.py").read_text()


class WithdrawSamePanel(unittest.TestCase):
    def test_withdraw_edits_panel(self):
        seg = HANDLERS.split('if data == "bank:withdraw":')[1]
        seg = seg.split('if data == "bank:change_account":')[0]
        self.assertIn("query.edit_message_text", seg)
        self.assertNotIn("send_message", seg)
        self.assertIn(
            '{"panel_message_id": query.message.message_id}', seg)
        # Saeed 2026-12-17 photo layout + red «بازگشت».
        self.assertIn("services.withdraw_text(", seg)
        self.assertIn('_btn("بازگشت", "bank:open", style="danger")', seg)

    @unittest.skipUnless(HAS_DEPS, "deps not installed")
    def test_withdraw_text_photo_layout(self):
        from app import services
        txt = services.withdraw_text("100030009000", 0, "250000")
        self.assertIn("برداشت میوپوینت", txt)
        self.assertIn("شماره حساب مقصد:\n100030009000", txt)
        self.assertIn("موجودی قابل برداشت: 0 میوپوینت", txt)
        self.assertIn("حداقل مبلغ برداشت: 5,000,000 میوپوینت", txt)
        self.assertIn("کارمزد برداشت: 250,000 میوپوینت", txt)
        self.assertIn("مبلغ برداشت رو در جواب همین پنل بفرست", txt)
        self.assertIn("ثبت نشده", services.withdraw_text(None, 0, None))

    def test_withdraw_registered_says_new_balance(self):
        # Saeed 2026-12-30 exact confirmation panel.
        seg = HANDLERS.split("✅ درخواست برداشت ثبت شد.")[1]
        seg = seg.split("در حال بررسی توسط ادمین")[0]
        self.assertIn("🧾 شماره برداشت: #{withdraw_no}", seg)
        self.assertIn("💸 کارمزد برداشت: {fmt(int(fee_amount))} میوپوینت", seg)
        self.assertIn("💰 مبلغ برداشت شده: {fmt(amount)} میوپوینت", seg)
        self.assertIn("🪙 موجودی جدید: {fmt(new_balance)} میوپوینت", seg)
        self.assertNotIn("حساب جدیدت", HANDLERS)


if __name__ == "__main__":
    unittest.main()
