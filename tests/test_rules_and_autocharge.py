"""Rules panel + instant deposit (Saeed, 2026-12-14 ~22:32 Tehran)."""
import pathlib
import unittest

APP = pathlib.Path(__file__).resolve().parent.parent / "app"
HANDLERS = (APP / "handlers.py").read_text()
SERVICES = (APP / "services.py").read_text()
DB = (APP / "db.py").read_text()


class RulesPanel(unittest.TestCase):
    def test_button_and_callback(self):
        self.assertIn('"✍️ قوانین کازینو", "rules:show"', HANDLERS)
        self.assertIn('if data == "rules:show":', HANDLERS)
        self.assertIn("services.RULES_TEXT", HANDLERS)

    def test_rules_cover_money(self):
        for frag in ("5,000,000", "10٪ کمیسیون", "90٪",
                     "250,000", "ثبت تراکنش", "انتقال میو پوینت"):
            self.assertIn(frag, SERVICES)


class AutoCharge(unittest.TestCase):
    def test_receipt_charges_immediately(self):
        self.assertIn("async def _auto_charge_receipt", HANDLERS)
        self.assertIn("await _auto_charge_receipt(update, context)",
                      HANDLERS)
        self.assertIn("db.claim_deposit(", HANDLERS)
        self.assertIn("async def find_user_by_payer", DB)


if __name__ == "__main__":
    unittest.main()
