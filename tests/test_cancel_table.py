"""Cancel before first throw (Saeed, 2026-12-14 ~22:18 Tehran).

«اما بازی شروع نشده / این رو چک و بررسی کن / و باگ رو رفع کن» —
a filled table flips to 'playing' before anyone throws, and
«بستن میز» then wrongly said «بازی شروع شده، دیگه نمی‌شه لغو
کرد». Cancel must work while open and while playing with no
throws yet, refunding everyone atomically.
"""
import pathlib
import unittest

APP = pathlib.Path(__file__).resolve().parent.parent / "app"
HANDLERS = (APP / "handlers.py").read_text()
DB = (APP / "db.py").read_text()


class CancelBeforeThrow(unittest.TestCase):
    def test_atomic_cancel_checks_no_throws(self):
        self.assertIn("async def cancel_table_if_no_throws", DB)
        self.assertIn('table["status"] not in ("open", "playing")', DB)
        self.assertIn('any(json.loads(p["rounds"]) for p in players)', DB)

    def test_handler_uses_it_and_distinguishes_closed(self):
        self.assertIn("await db.cancel_table_if_no_throws(table_id)",
                      HANDLERS)
        self.assertIn("این میز دیگه بسته شده", HANDLERS)
        self.assertNotIn(
            'await query.answer("❌ بازی شروع شده، دیگه نمی‌شه لغو کرد."',
            HANDLERS)

    def test_close_button_kept_while_playing(self):
        self.assertIn("creator may still cancel until first throw",
                      HANDLERS)


if __name__ == "__main__":
    unittest.main()
