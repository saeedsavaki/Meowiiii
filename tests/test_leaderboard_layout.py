"""Leaderboard spacing/alignment (Saeed, 2026-12-17).

People in all 4 leaderboard categories must be spaced apart, not
packed together, and Persian and English names must sit in the same
column on the same side — not Persian on the right and English on
the left. That is the RLM + FSI/PDI wrapping in services._lb_lines.
"""
import sys
import types
import unittest

for _m in ("asyncpg", "redis", "dotenv"):
    sys.modules.setdefault(_m, types.ModuleType(_m))
sys.modules["dotenv"].load_dotenv = lambda *a, **k: None

from app import services  # noqa: E402

ROWS = [
    {"telegram_id": 1, "first_name": "سعید ساواکی", "balance": 50_000_000,
     "total_won": 9_000_000, "wins": 3, "games": 7,
     "volume": 20_000_000, "entries": 4},
    {"telegram_id": 2, "first_name": "John Smith", "balance": 40_000_000,
     "total_won": 8_000_000, "wins": 2, "games": 6,
     "volume": 15_000_000, "entries": 3},
    {"telegram_id": 3, "first_name": "مریم", "balance": 30_000_000,
     "total_won": 7_000_000, "wins": 1, "games": 5,
     "volume": 10_000_000, "entries": 2},
]

ALL = (services.leaderboard_winners_text, services.leaderboard_games_text,
       services.leaderboard_rich_text, services.leaderboard_whales_text)


class LeaderboardLayout(unittest.TestCase):
    def test_all_four_categories_spaced_and_aligned(self):
        for fn in ALL:
            text = fn(ROWS)
            # Blank line between people: entries are not packed.
            self.assertIn("\n\n\u200f🥈", text)
            self.assertIn("\n\n\u200f🥉", text)
            # Every name line is an RTL paragraph (leading RLM) with the
            # name bidi-isolated, Persian and English alike.
            self.assertIn("\u200f🥇 \u2068سعید ساواکی\u2069", text)
            self.assertIn("\u200f🥈 \u2068John Smith\u2069", text)
            self.assertIn("\u200f🥉 \u2068مریم\u2069", text)
            # Amount on its own line under the name.
            self.assertIn("\n\u200f↳ ", text)

    def test_crafted_name_cannot_break_layout(self):
        rows = [dict(ROWS[0], first_name="Evil\u202e\nName")]
        text = services.leaderboard_rich_text(rows)
        self.assertIn("\u2068EvilName\u2069", text)
        self.assertNotIn("\u202e", text)

    def test_empty(self):
        self.assertIn("هنوز کسی نیست", services.leaderboard_rich_text([]))


if __name__ == "__main__":
    unittest.main()
