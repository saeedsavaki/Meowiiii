"""Withdraw prompt in same panel (Saeed, 2026-12-14 ~22:22 Tehran).

«برای برداشت از بانک پنل جدا باز میکنه / این رو بررسی کن» —
bank:withdraw must edit the bank panel in place, not send a new
message, and the amount reply targets that same panel id.
"""
import pathlib
import unittest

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


if __name__ == "__main__":
    unittest.main()
