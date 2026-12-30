"""Penalty game ⚽ (Saeed, 2026-12-30).

Two players like dart: each throws ⚽ once, higher value wins,
tie refunds. «پنالتی» button beside «شیر یا خط» in the menu,
«میز خصوصی» full width below them. «پنالتی 5000000» and
«فوتبال 5000000» both work, private-table penalty works
(پنالتی/فوتبال), premium football emoji 5909035835700813951 on
the button, and پنالتی is named in the entry text, menu, rules
and /start help.
"""
import pathlib
import unittest

try:
    from app import handlers as _handlers  # noqa: F401
except Exception:  # deps missing; source-only tests still run
    _handlers = None

ROOT = pathlib.Path(__file__).resolve().parent.parent
HANDLERS = (ROOT / "app" / "handlers.py").read_text()
CONFIG = (ROOT / "app" / "config.py").read_text()


class PenaltyGame(unittest.TestCase):
    def test_game_registered_like_dart(self):
        from app import handlers, services
        self.assertIn("penalty", handlers.MINI_GAMES)
        self.assertEqual(services.GAME_EMOJI["penalty"], "⚽")
        self.assertEqual(services.game_label("penalty"), "⚽ پنالتی")
        self.assertEqual(handlers._PRIVATE_GAMES["پنالتی"], "penalty")
        self.assertEqual(handlers._PRIVATE_GAMES["فوتبال"], "penalty")

    def test_menu_button_beside_coin_flip_private_below(self):
        from app.handlers import _menu_keyboard
        rows = _menu_keyboard().inline_keyboard
        labels = [[b.text for b in row] for row in rows]
        self.assertIn(["شیر یا خط", "پنالتی"], labels)
        private = [row for row in labels if row == ["میز خصوصی"]]
        self.assertEqual(len(private), 1)
        coin_row = labels.index(["شیر یا خط", "پنالتی"])
        self.assertEqual(labels[coin_row + 1], ["میز خصوصی"])
        penalty_btn = rows[coin_row][1]
        self.assertEqual(penalty_btn.callback_data, "game:penalty")
        self.assertEqual(penalty_btn.icon_custom_emoji_id,
                         "5909035835700813951")

    def test_text_commands_both_words(self):
        self.assertIn(
            'mini_game_cmd(update, context, "penalty", text[6:].strip())',
            HANDLERS)
        self.assertEqual(HANDLERS.count('"penalty", text[6:]'), 2)
        self.assertIn("پنالتی 5000000", HANDLERS)

    def test_named_in_entry_menu_rules_start(self):
        from app import services
        self.assertIn("پنالتی", services.ENTRY_TEXT)
        self.assertIn("⚽ پنالتی", services.MENU_TEXT)
        self.assertIn("پنالتی", services.RULES_TEXT)
        self.assertIn("`پنالتی 5000000`", HANDLERS)  # /start help
        self.assertIn("5909035835700813951", CONFIG)

    def test_premium_football_entity(self):
        from app.premium import premium_entities
        ents = premium_entities("⚽ پنالتی")
        self.assertEqual([e.custom_emoji_id for e in ents],
                         ["5909035835700813951"])

    def test_join_button_renamed(self):
        # Item 4 of the same list: «بشین سر میز» -> «پیوستن به میز قمار»
        # on the table panel, big-table announcement and the
        # private-table password error.
        self.assertNotIn("بشین سر میز", HANDLERS)
        self.assertIn("🔥 پیوستن به میز قمار", HANDLERS)
        self.assertIn("پیوستن به میز قمار 👇", HANDLERS)

    def test_fire_swords_skull_premium_ids(self):
        # Items 5-7: fire = joker id, swords and skull new ids,
        # everywhere via config (texts + buttons).
        from app.config import premium_emoji_id
        self.assertEqual(premium_emoji_id("fire"),
                         "5875308385238262342")
        self.assertEqual(premium_emoji_id("swords"),
                         "5909260380886014884")
        self.assertEqual(premium_emoji_id("skull"),
                         "5872823922751185495")
        self.assertNotIn("5960625586995994541\",", CONFIG)


if __name__ == "__main__":
    unittest.main()
