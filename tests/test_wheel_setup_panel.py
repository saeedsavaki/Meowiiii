"""Wheel setup panel (Saeed, 2026-12-30).

Count buttons «2» and «3» side by side, «2 Vs 2» full width
below. Buttons: «تغییر مبلغ ورودی» and «تعیین تعداد بازیکن».
Panel: «میز قمار را بچینید ❗ / مبلغ ورودی: ... / تعداد بازیکن:
2 (2 پیشی) یا 3 (3 پیشی) یا 2 Vs 2 (4 پیشی)». Choosing amount:
«شما درحال تعیین مبلغ ورودی گردونه می‌باشید. لطفا مبلغ ورودی را
در جواب همین پنل وارد کنید.» Choosing count: «شما درحال تعیین
تعداد بازیکن می‌باشید.»
"""
import unittest


try:
    from app import handlers as _handlers  # noqa: F401
except Exception:  # deps missing; source-only tests still run
    _handlers = None

class WheelSetupPanel(unittest.TestCase):
    def test_panel_text(self):
        from app import services
        txt = services.setup_text(None, None, None)
        self.assertIn("میز قمار را بچینید ❗", txt)
        self.assertIn("مبلغ ورودی:", txt)
        self.assertIn("تعداد بازیکن:", txt)
        self.assertIn("2 (2 پیشی)",
                      services.setup_text(5_000_000, "2", None))
        self.assertIn("3 (3 پیشی)",
                      services.setup_text(5_000_000, "3", None))
        self.assertIn("2 Vs 2 (4 پیشی)",
                      services.setup_text(5_000_000, "2v2", None))
        self.assertIn("5,000,000",
                      services.setup_text(5_000_000, "2", None))

    def test_awaiting_prompts_exact(self):
        from app import services
        self.assertIn(
            "شما درحال تعیین مبلغ ورودی گردونه می‌باشید. "
            "لطفا مبلغ ورودی را در جواب همین پنل وارد کنید.",
            services.setup_text(None, None, "amount"))
        self.assertIn(
            "شما درحال تعیین تعداد بازیکن می‌باشید.",
            services.setup_text(None, None, "count"))

    def test_count_buttons_layout(self):
        from app.handlers import _setup_keyboard
        rows = _setup_keyboard({"awaiting": "count"}).inline_keyboard
        self.assertEqual([b.text for b in rows[0]], ["2", "3"])
        self.assertEqual([b.text for b in rows[1]], ["2 Vs 2"])
        self.assertEqual(rows[0][0].callback_data, "wheel:count:2")
        self.assertEqual(rows[0][1].callback_data, "wheel:count:3")
        self.assertEqual(rows[1][0].callback_data, "wheel:count:2v2")

    def test_main_buttons_labels(self):
        from app.handlers import _setup_keyboard
        rows = _setup_keyboard({}).inline_keyboard
        labels = [row[0].text for row in rows]
        self.assertTrue(any("تغییر مبلغ ورودی" in x for x in labels))
        self.assertTrue(any("تعیین تعداد بازیکن" in x for x in labels))


if __name__ == "__main__":
    unittest.main()
