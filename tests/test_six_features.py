"""Six features (Saeed, 2026-12-14 ~23:29 Tehran, msgs 1649/1650):
شارژ سریع، اعلان میز بزرگ، آمار هر بازی در
پروفایل، ضداسپم، گزارش روزانه. (Tournament was not requested.)
"""
import pathlib
import unittest

APP = pathlib.Path(__file__).resolve().parent.parent / "app"
HANDLERS = (APP / "handlers.py").read_text()
DB = (APP / "db.py").read_text()
SERVICES = (APP / "services.py").read_text()
MAIN = (APP / "main.py").read_text()


class SixFeatures(unittest.TestCase):
    def test_quick_charge_button(self):
        self.assertIn("_charge_keyboard", HANDLERS)
        self.assertIn('"💰 شارژ سریع", "bank:open"', HANDLERS)

    def test_private_table_removed(self):
        # Saeed, 2026-12-15: «میز خصوصی رو فراموش کن» — removed fully.
        self.assertNotIn("میز خصوصی", HANDLERS)
        self.assertNotIn("table_pw:", HANDLERS)
        self.assertNotIn("_private_password_reply", HANDLERS)
        self.assertNotIn("private:open", HANDLERS)

    def test_big_table_announcement(self):
        self.assertIn("_announce_big_table", HANDLERS)
        self.assertIn("50_000_000", HANDLERS)

    def test_profile_per_game(self):
        self.assertIn("per_game", DB)
        self.assertIn("آمار هر بازی", SERVICES)

    def test_anti_spam(self):
        self.assertIn("_anti_spam", HANDLERS)
        self.assertIn("_LINK_RE", HANDLERS)
        self.assertIn("ارسال لینک تو گروه ممنوعه", HANDLERS)

    def test_daily_report(self):
        self.assertIn("async def daily_report", DB)
        self.assertIn("daily_report_job", MAIN)
        self.assertIn("run_daily", MAIN)
        self.assertIn("گزارش روزانه کازینو", MAIN)


if __name__ == "__main__":
    unittest.main()
