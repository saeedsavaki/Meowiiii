"""Saeed 2026-12-17: bank panel shows player's own account number
in the bot text (everyone may see it) + balance, واریز/برداشت side
by side, full-width تغییر شماره حساب."""
import importlib.util, pathlib, unittest
HAS_DEPS = all(importlib.util.find_spec(m) for m in ("telegram","asyncpg","redis","dotenv"))
HANDLERS = (pathlib.Path(__file__).parent.parent / "app" / "handlers.py").read_text()

class BankPanel(unittest.TestCase):
    @unittest.skipUnless(HAS_DEPS, 'deps not installed')
    def test_account_and_balance_in_text(self):
        from app import services
        txt = services.bank_text("037663870937", 12_500_000)
        self.assertIn("037663870937", txt)
        self.assertIn("💳 شماره حساب:", txt)
        self.assertIn("💰 موجودی شما:", txt)
        self.assertNotIn("حسابت", txt)
    @unittest.skipUnless(HAS_DEPS, 'deps not installed')
    def test_unregistered(self):
        from app import services
        self.assertIn("ثبت نشده", services.bank_text(None, 0))
    def test_buttons(self):
        # Saeed 2026-12-22: deposit premium ➕ (plus), green;
        # withdraw BUTTON red 'danger' with the red premium ➖
        # (line) icon before the label («منفی قرمز پریمیوم باشه،
        # بیاد جلوش مثل مثبت»); label has no unicode ➖.
        self.assertIn('_btn("➕ واریز", "bank:deposit", style="success", emoji="plus")', HANDLERS)
        self.assertIn('_btn("برداشت", "bank:withdraw", style="danger", emoji="line")', HANDLERS)
        self.assertIn('[_btn("💳 تغییر شماره حساب", "bank:change_account"', HANDLERS)
        self.assertNotIn("حساب من", HANDLERS)
        self.assertIn('bank_text(user.get("bank_account")', HANDLERS)
    @unittest.skipUnless(HAS_DEPS, 'deps not installed')
    def test_withdraw_button_red_premium_minus_deposit_green(self):
        from app.handlers import _bank_keyboard
        from app.config import premium_emoji_id
        dep, wd = _bank_keyboard().inline_keyboard[0]
        self.assertEqual(dep.style, "success")
        self.assertEqual(dep.icon_custom_emoji_id, premium_emoji_id("plus"))
        # Red button, red premium minus icon (rendered before the
        # label by Telegram), label itself plain «برداشت».
        self.assertEqual(wd.style, "danger")
        self.assertEqual(wd.text, "برداشت")
        self.assertEqual(wd.icon_custom_emoji_id, premium_emoji_id("line"))
    def test_balance_button_premium_coin_number_only(self):
        # Saeed 2026-12-30: green balance button, premium coin
        # 5825623013852192219 beside the number, label is only
        # the number (no «میو پوینت»); title «💰 موجودی شما:».
        seg = HANDLERS.split("async def balance_cmd")[1]
        seg = seg.split("# --- بانک")[0]
        self.assertIn('emoji="coin"', seg)
        self.assertIn('style="success"', seg)
        self.assertIn('"💰 موجودی شما:"', seg)
        self.assertNotIn("میو پوینت", seg.split("keyboard =")[1])
    def test_no_copy_intermediary_on_main_panel(self):
        # Saeed 2026-12-18: copy button only in the deposit guide.
        kb = HANDLERS.split("def _bank_keyboard")[1].split("\n\n\n")[0]
        self.assertNotIn("_copy_btn", kb)
        self.assertIn('_copy_btn("کپی شماره حساب واسطه"', HANDLERS)
if __name__ == "__main__":
    unittest.main()
