"""Fast button rate limit (Saeed, 2026-12-30).

Before: the whole button family was locked 2s («یه لحظه صبر کن»).
Now only the exact same button is locked 0.6s — moving between
buttons/panels is instant. Money buttons keep 2s so a double-tap
can never deduct twice: joining a table, closing a table,
creating a table by picking an amount, wheel player count.
"""
import pathlib
import unittest

try:
    from app import handlers as _handlers  # noqa: F401
except Exception:  # deps missing; source-only tests still run
    _handlers = None

ROOT = pathlib.Path(__file__).resolve().parent.parent
HANDLERS = (ROOT / "app" / "handlers.py").read_text()


class RateLimitFast(unittest.TestCase):
    def test_exact_button_key_not_family(self):
        self.assertIn('f"cb:{data}"', HANDLERS)
        self.assertNotIn("data.split(':')[0]", HANDLERS)

    def test_fast_buttons_06(self):
        from app.handlers import _callback_rate_seconds
        for data in ("menu:all", "bank:open", "bank:deposit",
                     "game:dart", "game:penalty", "wheel:open",
                     "wheel:amount", "wheel:count", "prof:show",
                     "lb:wins", "private:open", "rules:show"):
            self.assertEqual(_callback_rate_seconds(data), 0.6, data)

    def test_money_buttons_keep_2s(self):
        from app.handlers import _callback_rate_seconds
        for data in ("table:join:123", "table:join:123:1",
                     "table:cancel:123", "wheel:amt:5000000",
                     "wheel:count:2", "wheel:count:3",
                     "wheel:count:2v2", "game:dart:amt:5000000",
                     "game:penalty:amt:5000000",
                     "game:coin:amt:shir:5000000"):
            self.assertEqual(_callback_rate_seconds(data), 2.0, data)

    def test_subsecond_window_uses_px(self):
        self.assertIn("px=int(seconds * 1000)", HANDLERS)


if __name__ == "__main__":
    unittest.main()
