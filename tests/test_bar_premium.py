"""BAR slot symbol renders premium (Saeed 2026-12-22 01:14
screenshot: every table sticker premium except plain Latin BAR).

Cause: premium.py attached custom_emoji entities to the Latin
letters B/A/R; a custom_emoji entity must sit on an emoji, so
Telegram dropped it. Display now renders emoji fallbacks
(®️🅰️🅱️ logical, visual B-A-R in the RTL panel) and
the premium letters attach to those. Stored
symbols_text and game logic keep the literal "BAR".
"""
import unittest

from app import services
from app.config import premium_emoji_id
from app.premium import premium_entities
from app.wheel import (BAR_DISPLAY, display_symbols_text,
                       score_line)

BAR_IDS = {premium_emoji_id(c) for c in ("bar_b", "bar_a", "bar_r")}


def _frags(text, ents):
    raw = text.encode("utf-16-le")
    return [raw[e.offset * 2:(e.offset + e.length) * 2].decode(
        "utf-16-le") for e in ents]


class BarPremium(unittest.TestCase):
    def test_result_panel_bar_bar_bar_nine_premium_letters(self):
        table = {"game": "wheel", "entry_amount": 10000000}
        players = [
            {"user_id": 111, "slot": 1, "team": 1, "total_score": 1,
             "rounds": [{"score": 1,
                         "symbols_text": "BAR BAR BAR"}]},
            {"user_id": 222, "slot": 2, "team": 2, "total_score": 7,
             "rounds": [{"score": 7,
                         "symbols_text": "🍋 🍇 BAR"}]},
        ]
        text = services.result_text(
            table, players, {111: "سعید", 222: "Mmd"}, [222],
            18000000, 2000000)
        self.assertNotIn("BAR", text)
        self.assertEqual(text.count(BAR_DISPLAY), 4)
        ents = premium_entities(text)
        bar = [e for e in ents
               if str(e.custom_emoji_id) in BAR_IDS]
        self.assertEqual(len(bar), 12)  # 4 BAR x 3 letters
        self.assertEqual(
            _frags(text, sorted(bar, key=lambda e: e.offset)),
            ["®️", "🅰️", "🅱️"] * 4)
        spans = sorted((e.offset, e.offset + e.length)
                       for e in ents)
        for (s1, e1), (s2, _e2) in zip(spans, spans[1:]):
            self.assertLessEqual(e1, s2)  # no overlaps

    def test_score_line_display_only_stored_unchanged(self):
        rounds = [{"score": 7, "symbols_text": "🍋 🍇 BAR"}]
        line = score_line(rounds)
        self.assertIn(BAR_DISPLAY, line)
        self.assertNotIn("BAR", line)
        self.assertEqual(rounds[0]["symbols_text"], "🍋 🍇 BAR")
        # Non-slot tokens keep logical order; only exact BAR
        # tokens become the reversed-letter display form.
        self.assertEqual(
            display_symbols_text("BARBARA BAR"),
            f"BARBARA {BAR_DISPLAY}")

    def test_latin_bar_and_names_untouched(self):
        text = "BARBARA و BAR و ® تنها"
        ents = premium_entities(text)
        self.assertFalse(
            [e for e in ents
             if str(e.custom_emoji_id) in BAR_IDS])


if __name__ == "__main__":
    unittest.main()
