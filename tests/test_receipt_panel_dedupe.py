"""Saeed screenshot 2026-12-31: player paid, receipt charged
5,000,000 (balance 10,000,000), then tapped «تراکنش های اخیر»
and the same transfer charged again (15,000,000). Cause: the
card-to-card receipt has no date/time and no source account, so
its tx_key was None, while the panel's was datetime-based —
dedupe never saw they were one transfer. Official guide flow:
بانک میویی -> کارت به کارت -> تایید «تراکنش موفقیت آمیز بود» ->
بانک میویی -> «تراکنش های اخیر» -> forward panel to auto-charge;
if not charged, reply «ثبت تراکنش 5m» on the panel. One transfer
must credit exactly once across receipt and panel, second time
«⚠️ این تراکنش قبلاً ثبت و شارژ شده.»"""
import unittest

from app.handlers import _deposit_tx_identities

SRC = "100030009000"
RECEIPT = """کارت به کارت میویی
شماره حساب مقصد : 445566778899
به نام : Mmd mehdi MY AGE APP
مبلغ کارت به کارت : 5,000,000
کارمزد 1% : (50,000)
تراکنش موفقیت آمیز بود
موجودی حسابت : 418,037"""
PANEL = """بانک میویی
شماره حساب : 100030009000
به نام : Mmd
موجودی حساب : 418,037
تراکنش های اخیر
کارت به کارت میویی
شماره حساب مقصد : 445566778899
به نام : Mmd mehdi MY AGE APP
مبلغ انتقال یافته : 5,000,000
تاریخ : 10 دی 1405 , 13:11"""


class ClaimStore:
    """Mirror of db.claim_deposit identity guard."""
    def __init__(self):
        self.rows = []

    def claim(self, keys):
        for key, limit in keys:
            claimed = sum(1 for row in self.rows if key in row)
            if claimed >= max(1, limit):
                return None
        self.rows.append([k for k, _ in keys])
        return True


class ReceiptPanelDedupe(unittest.TestCase):
    def test_receipt_then_panel_charges_once(self):
        store = ClaimStore()
        receipt_keys = _deposit_tx_identities(
            RECEIPT, 5_000_000, 111, SRC)
        self.assertTrue(receipt_keys)  # was []/None before fix
        self.assertTrue(store.claim(receipt_keys))
        panel_keys = _deposit_tx_identities(PANEL, 5_000_000, 111, SRC)
        self.assertIsNone(store.claim(panel_keys))  # duplicate msg path

    def test_panel_then_receipt_charges_once(self):
        store = ClaimStore()
        self.assertTrue(store.claim(
            _deposit_tx_identities(PANEL, 5_000_000, 111, SRC)))
        self.assertIsNone(store.claim(
            _deposit_tx_identities(RECEIPT, 5_000_000, 111, SRC)))

    def test_separate_same_amount_deposits_both_charge(self):
        store = ClaimStore()
        self.assertTrue(store.claim(
            _deposit_tx_identities(RECEIPT, 5_000_000, 111, SRC)))
        receipt2 = RECEIPT.replace("418,037", "5,368,037")
        panel2 = PANEL.replace("418,037", "5,368,037").replace(
            "13:11", "14:02")
        self.assertTrue(store.claim(
            _deposit_tx_identities(receipt2, 5_000_000, 111, SRC)))
        self.assertIsNone(store.claim(
            _deposit_tx_identities(panel2, 5_000_000, 111, SRC)))


if __name__ == "__main__":
    unittest.main()
