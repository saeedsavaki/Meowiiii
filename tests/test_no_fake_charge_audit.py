import types, unittest
class NoFakeCharge(unittest.TestCase):
    def test_receipt_destination_not_account(self):
        import app.handlers as h
        receipt="کارت به کارت میویی\nشماره حساب مقصد : 999988887777\nبه نام : Victim\nتراکنش موفقیت آمیز بود"
        self.assertIsNone(h._account_from_panel(receipt))
        self.assertFalse(h._is_bank_panel_text(receipt))
    def test_bank_panel_ok(self):
        import app.handlers as h
        panel="بانک میویی\nشماره حساب : 100030009000\nبه نام : Mmd"
        self.assertTrue(h._is_bank_panel_text(panel))
        self.assertEqual(h._account_from_panel(panel),"100030009000")
