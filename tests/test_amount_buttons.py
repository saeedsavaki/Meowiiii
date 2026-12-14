"""Glass amount buttons on every game panel (Saeed, 2026-12-14).

«چرا هنوز میز رو میخاد تو پنل جدا باز کنه برای همه بازیا
همینطوره / بنظرت اگه چنتا دکمه شیشه ای اینجا اضافه کنیم مشکل
درست میشه؟» — the mini-game panel only said «بنویس تاس 5000000»,
so creating a table meant typing a command and getting a
separate table message. Now every game panel (dice, bowling,
basketball, dart, coin, wheel) carries preset amount buttons
plus «مبلغ دلخواه», and the table edits that same panel.
"""
import pathlib
import unittest

APP = pathlib.Path(__file__).resolve().parent.parent / "app"
SRC = (APP / "handlers.py").read_text()


class AmountButtons(unittest.TestCase):
    def test_presets_follow_min_entry(self):
        self.assertIn("settings.min_entry * mult", SRC)
        self.assertIn("(1, 2, 4, 10, 20)", SRC)

    def test_mini_game_panel_has_amount_and_custom_buttons(self):
        self.assertIn('f"game:{game}:amt:{amount}"', SRC)
        self.assertIn('f"game:{game}:custom"', SRC)
        self.assertIn("مبلغ دلخواه", SRC)
        # The old type-it-yourself instruction is gone.
        self.assertNotIn("برای ساخت میز بنویس", SRC)

    def test_coin_picks_side_then_amount(self):
        self.assertIn('"game:coin:side:shir"', SRC)
        self.assertIn('"game:coin:side:khat"', SRC)
        self.assertIn('f"game:coin:amt:{side}:{amount}"', SRC)
        self.assertIn('f"game:coin:custom:{side}"', SRC)

    def test_table_created_inside_panel_with_double_tap_lock(self):
        self.assertIn("mini_create:{chat_id}:{panel_message_id}", SRC)
        self.assertIn("nx=True", SRC)
        self.assertIn("panel_message_id=panel_message_id", SRC)

    def test_custom_amount_reply_wired(self):
        self.assertIn("async def _mini_amount_reply", SRC)
        self.assertIn("await _mini_amount_reply(update, context)", SRC)
        self.assertIn("mini_amount:{chat_id}:{user_id}", SRC)

    def test_wheel_setup_has_amount_buttons(self):
        self.assertIn('f"wheel:amt:{amount}"', SRC)
        self.assertIn('"wheel:custom"', SRC)
        self.assertIn('data.startswith("wheel:amt:")', SRC)


if __name__ == "__main__":
    unittest.main()
