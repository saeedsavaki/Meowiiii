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
            self.assertIn("\n\n\u200f2️⃣", text)
            self.assertIn("\n\n\u200f3️⃣", text)
            # Every name line is an RTL paragraph (leading RLM) with the
            # name bidi-isolated, Persian and English alike.
            self.assertIn("🏆 لیدربرد پیشی‌های میویی 🐱", text)
            self.assertIn("\u2068سعید ساواکی\u2069", text)
            self.assertIn("\u2068John Smith\u2069", text)
            self.assertIn("\u2068مریم\u2069", text)
            # Amount on its own line under the name, no ↳ arrow
            # (Saeed 2026-12-17 evening, all 4 categories).
            self.assertNotIn("↳", text)

    def test_crafted_name_cannot_break_layout(self):
        rows = [dict(ROWS[0], first_name="Evil\u202e\nName")]
        text = services.leaderboard_rich_text(rows)
        self.assertIn("\u2068EvilName\u2069", text)
        self.assertNotIn("\u202e", text)

    def test_top5_only_with_all_titles(self):
        rows = [dict(ROWS[0], telegram_id=i, first_name=f"p{i}")
                for i in range(1, 9)]
        text = services.leaderboard_games_text(rows)
        for title in ("سلطان میوخل‌های کازینو", "پنجول‌طلایی میز",
                      "میوخل همیشه‌بیدار", "پیشی شب‌زنده‌دار",
                      "بچه‌پیشی میزنشین"):
            self.assertIn(title, text)
        self.assertIn("🐾 پنجول‌زدن‌ها", text)
        self.assertNotIn("p6", text)

    def test_viewer_rank_line_at_bottom(self):
        # Saeed, 2026-12-17 (msg 2067): «رتبه شما : 85 (90,000 میوپوینت)»
        text = services.leaderboard_rich_text(
            ROWS, me={"rank": 85, "value": 90_000})
        self.assertTrue(text.rstrip().endswith("✨ رتبه شما : 85 (90,000 میوپوینت)"))
        wins = services.leaderboard_winners_text(
            ROWS, me={"rank": 383, "value": 5})
        self.assertIn("🏆 شکار برد : 3 برد", wins)
        self.assertIn("رتبه شما : 383 (5 برد)", wins)
        games = services.leaderboard_games_text(
            ROWS, me={"rank": 3, "value": 7})
        self.assertIn("🐾 پنجول‌زدن‌ها : 7 بار", games)
        self.assertIn("رتبه شما : 3 (7 بار)", games)
        for fn in ALL:
            if fn is services.leaderboard_rich_text:
                continue  # rich has its own empty line, tested below
            self.assertIn("✨ رتبه شما : — (هنوز رکوردی نداری)", fn(ROWS, me={}))
            self.assertNotIn("رتبه شما", fn(ROWS))
        self.assertNotIn("رتبه شما", services.leaderboard_rich_text(ROWS))

    def test_rich_anbar_line_and_empty_rank(self):
        # Saeed, 2026-12-17 (msg 2080): «🪙 انبار میوپوینت : X
        # میوپوینت»; zero balance -> «رتبه شما : هنوز انبارت
        # خالیه», with balance -> rank + amount.
        text = services.leaderboard_rich_text(ROWS)
        self.assertIn("🪙 انبار میوپوینت : 50,000,000 میوپوینت", text)
        for me in ({}, {"rank": 9, "value": 0}):
            empty = services.leaderboard_rich_text(ROWS, me=me)
            self.assertIn("✨ رتبه شما : هنوز انبارت خالیه 😸", empty)
        ranked = services.leaderboard_rich_text(
            ROWS, me={"rank": 9, "value": 200_000})
        self.assertIn("رتبه شما : 9 (200,000 میوپوینت)", ranked)
        self.assertNotIn("هنوز انبارت خالیه", ranked)

    def test_whales_pay_miz_line_and_rank(self):
        # Saeed, 2026-12-17 (msg 2083): «💰 پای میز ریخته : X
        # میوپوینت», no table count; رتبه شما by total wagered.
        text = services.leaderboard_whales_text(
            ROWS, me={"rank": 404, "value": 137_400_000})
        self.assertIn("💰 پای میز ریخته : 20,000,000 میوپوینت", text)
        self.assertNotIn("میز)", text)
        self.assertIn("رتبه شما : 404 (137,400,000 میوپوینت)", text)

    def test_category_headers_subtitles_titles(self):
        wins = services.leaderboard_winners_text(ROWS)
        self.assertIn("🏆 شکارچی‌های برد : پیشی‌هایی که پنجولشون همیشه برنده‌ست 🐱", wins)
        for title in ("شاه‌پنجول شانس", "پیشی افسانه‌ای", "میوخل خوش‌شانس"):
            self.assertIn(title, wins)
        games = services.leaderboard_games_text(ROWS)
        self.assertIn("🎰 پرقمارترین پیشی‌ها : پیشی‌هایی که از پای میز جُم نمی‌خورن 🐾", games)
        rich = services.leaderboard_rich_text(ROWS)
        self.assertIn("🪙 میولدارهای میویی : پیشی‌هایی که انبار ماهی‌شون از همه پُره 🐱", rich)
        for title in ("شاه‌میولدارها", "میولدارِ اعظم", "پیشیِ پول‌دارِ محله"):
            self.assertIn(title, rich)
        whales = services.leaderboard_whales_text(ROWS)
        self.assertIn("💰 دل‌گنده‌های میز : پیشی‌هایی که بی‌ترس میوپوینت پای میز می‌ریزن 🐱", whales)
        for title in ("پادشاه ریسک‌پیشی‌ها", "میوخل دل‌گنده", "پیشی بی‌باک"):
            self.assertIn(title, whales)
        for fn in ALL:
            self.assertIn("🏆 لیدربرد پیشی‌های میویی 🐱", fn(ROWS))

    def test_button_icons_and_trophy_id(self):
        import pathlib
        handlers = (pathlib.Path(__file__).parent.parent
                    / "app" / "handlers.py").read_text()
        config = (pathlib.Path(__file__).parent.parent
                  / "app" / "config.py").read_text()
        self.assertIn('_btn("🏆 شکارچی‌های برد", "lb:wins", style="success", emoji="trophy")', handlers)
        self.assertIn('_btn("🪙 میولدارها", "lb:rich", style="primary", emoji="coin")', handlers)
        self.assertIn('_btn("💰 دل‌گنده‌ها", "lb:whales", style="success", emoji="money")', handlers)
        self.assertIn("5873162413418750112", config)

    def test_empty(self):
        self.assertIn("هنوز کسی نیست", services.leaderboard_rich_text([]))


if __name__ == "__main__":
    unittest.main()
