"""Typed intent amount alone must never credit (Saeed, 2026-12-15).

He typed «6m 445566778899», deliberately did not complete the
transfer, replied «ثبت تراکنش» and was credited 6,000,000. The
panel itself must list a matching transfer before auto-credit.
"""
import pathlib
import unittest

HANDLERS = (pathlib.Path(__file__).resolve().parent.parent
            / "app/handlers.py").read_text()


class IntentNeedsProof(unittest.TestCase):
    def test_no_unconditional_intent_credit(self):
        self.assertNotIn("intent amount is the proof", HANDLERS)
        self.assertIn("Intent amount alone is NEVER proof", HANDLERS)

    def test_matching_panel_entry_required(self):
        self.assertIn('e["amount"] == int(_intent) and e["occurred_at"]',
                      HANDLERS)
        self.assertIn("تراکنشی با این مبلغ توی «تراکنش‌های اخیر» نیست",
                      HANDLERS)


if __name__ == "__main__":
    unittest.main()
