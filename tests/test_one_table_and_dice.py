"""One active table per player + dice fallback (Saeed 2026-12-18).

«یه بازیکن نباید همزمان بتونه تو ۲ تا میز بشینه وقتی بازیش تموم
بتونه بره میز بعدی» and «وقتی اسلات ریپلای میزنی روشون نمیخونه».
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB = (ROOT / "app" / "db.py").read_text(encoding="utf-8")
HANDLERS = (ROOT / "app" / "handlers.py").read_text(encoding="utf-8")
MAIN = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
SERVICES = (ROOT / "app" / "services.py").read_text(encoding="utf-8")


class OneActiveTable(unittest.TestCase):
    def test_create_refuses_second_active_table_before_deduct(self):
        create = DB.split("async def create_table")[1].split("async def get_table")[0]
        self.assertIn('raise ValueError("already_at_table")', create)
        self.assertLess(create.index("already_at_table"),
                        create.index("balance = balance -"))

    def test_join_refuses_second_active_table(self):
        join = DB.split("async def join_table")[1].split("async def record_spin")[0]
        self.assertIn('return False, "already_at_table"', join)
        self.assertLess(join.index("already_at_table"),
                        join.index("balance = balance -"))

    def test_active_means_open_or_playing_only(self):
        self.assertIn("t.status IN ('open', 'playing')", DB)

    def test_all_create_paths_surface_the_reason(self):
        # mini panel, mini typed, wheel setup, qamar shortcut, private
        self.assertGreaterEqual(HANDLERS.count("already_at_table"), 6)
        self.assertIn('"already_at_table": ALREADY_AT_TABLE_TEXT', HANDLERS)


class DiceReading(unittest.TestCase):
    def test_all_game_dice_filters_registered(self):
        # Dice.ALL (2026-12-20): every throw reaches on_slot_dice,
        # which checks the emoji itself — no per-emoji filter can
        # drop a slot throw before the handler sees it.
        self.assertIn("filters.Dice.ALL", MAIN)
        self.assertIn("filters.Sticker.ALL", MAIN)

    def test_game_emoji_map_complete(self):
        for game, emoji in (("wheel", "🎰"), ("dice", "🎲"),
                            ("bowling", "🎳"), ("basketball", "🏀"),
                            ("dart", "🎯")):
            self.assertIn(f'"{game}": "{emoji}"', SERVICES)

    def test_dice_fallback_to_own_playing_table(self):
        dice = HANDLERS.split("async def on_slot_dice")[1].split(
            "async def _announce_result")[0]
        self.assertIn("get_playing_tables_for_user", dice)
        # throw lands on first playing table still owing a throw,
        # even if replied panel is finished/already-thrown/second table
        self.assertIn("for cand in candidates:", dice)
        self.assertIn('cand["status"] != "playing"', dice)
        self.assertIn("len(cand_me[\"rounds\"]) >= ROUNDS_PER_PLAYER", dice)
        # handler errors never leave a throw silent
        self.assertIn("add_error_handler(on_error)", MAIN)
        self.assertIn("پرتابت ثبت نشد، یه خطای داخلی", MAIN)
        self.assertNotIn("len(mine) == 1", dice)
        # newest playing table first + panel id also matches
        self.assertIn("ORDER BY t.created_at DESC", DB)
        self.assertIn("panel_message_id = $2", DB)
        # no silent drop: reason replied on the panel
        self.assertIn("پرتابت حساب نشد؛ میز فعالی", dice)
        self.assertIn("تو بازیکن این میز نیستی", dice)
        # text/premium emoji throw gets guidance, not silence
        self.assertIn("این ایموجی متنی/پریمیومه", HANDLERS)
        # forwarded/inline dice still rejected (old value, not a throw)
        self.assertIn("forward_origin", dice)
        self.assertIn("via_bot", dice)


if __name__ == "__main__":
    unittest.main()
