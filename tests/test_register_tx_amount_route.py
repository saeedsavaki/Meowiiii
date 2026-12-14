"""«ثبت تراکنش 8m» must route to register_tx_cmd (2026-12-15).

The invalid-receipt error tells players «اگه باز نشد، مبلغ رو هم
بنویس: ثبت تراکنش 8m», but on_text only matched the exact bare
«ثبت تراکنش», so the amount form was silently ignored in the group
(Saeed screenshot 00:24: «باز گاف دادی»).
"""
import pathlib
import unittest

SRC = pathlib.Path(__file__).resolve().parent.parent / "app" / "handlers.py"


class RegisterTxAmountRouteTest(unittest.TestCase):
    def test_amount_form_routes(self):
        src = SRC.read_text(encoding="utf-8")
        self.assertIn('text.startswith("ثبت تراکنش ")', src)

    def test_manual_amount_parsed_in_register_tx(self):
        src = SRC.read_text(encoding="utf-8")
        self.assertIn("_parse_coin_amount(arg_parts[-1])", src)


if __name__ == "__main__":
    unittest.main()
