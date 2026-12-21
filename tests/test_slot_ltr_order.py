"""Slot symbols read left-to-right like the reels (Saeed
2026-12-22 01:25 screenshot).

BAR had turned premium but rendered RAB, and the whole reel
sequence was reversed inside the RTL Persian panel: score 12
(reels 7 🍋 BAR) showed BAR 🍋 7, score 29 (BAR 7 🍇) showed
🍇 7 RAB. Emoji are bidi-neutral, so the RTL paragraph laid them
out right-to-left. Display now wraps the sequence in an LTR
isolate (U+2066..U+2069); stored symbols_text is untouched and
premium entities keep correct UTF-16 offsets.
"""
import unittest

from app import services
from app.config import premium_emoji_id
from app.premium import premium_entities
from app.wheel import (BAR_DISPLAY, LTR_ISOLATE, POP_ISOLATE,
                       decode_slot, display_symbols_text, score_line)

SLOT_IDS = {premium_emoji_id(c) for c in
            ("grape", "lemon", "seven", "bar_b", "bar_a", "bar_r")}


def _frags(text, ents):
    raw = text.encode("utf-16-le")
    return [raw[e.offset * 2:(e.offset + e.length) * 2].decode(
        "utf-16-le") for e in ents]


class SlotLtrOrder(unittest.TestCase):
    def test_score_12_and_29_logical_order_in_ltr_isolate(self):
        # Stored order is the reel order, left to right.
        self.assertEqual(decode_slot(12), ("7️⃣", "🍋", "BAR"))
        self.assertEqual(decode_slot(29), ("BAR", "7️⃣", "🍇"))
        line12 = score_line(
            [{"score": 12, "symbols_text": "7️⃣ 🍋 BAR"}])
        self.assertIn(
            f"{LTR_ISOLATE}7️⃣ 🍋 {BAR_DISPLAY}{POP_ISOLATE}", line12)
        line29 = score_line(
            [{"score": 29, "symbols_text": "BAR 7️⃣ 🍇"}])
        self.assertIn(
            f"{LTR_ISOLATE}{BAR_DISPLAY} 7️⃣ 🍇{POP_ISOLATE}", line29)

    def test_premium_entities_offsets_with_isolate(self):
        text = ("🐱 امتیاز: 12 | "
                + display_symbols_text("7️⃣ 🍋 BAR") + "\n"
                + "🐱 امتیاز: 29 | "
                + display_symbols_text("BAR 7️⃣ 🍇"))
        ents = premium_entities(text)
        slot = [e for e in ents
                if str(e.custom_emoji_id) in SLOT_IDS]
        # Logical (reel) order, BAR letters B-A-R, offsets exact
        # despite the isolate control chars.
        self.assertEqual(
            _frags(text, sorted(slot, key=lambda e: e.offset)),
            ["7️⃣", "🍋", "🅱️", "🅰️", "®️",
             "🅱️", "🅰️", "®️", "7️⃣", "🍇"])
        spans = sorted((e.offset, e.offset + e.length)
                       for e in ents)
        for (s1, e1), (s2, _e2) in zip(spans, spans[1:]):
            self.assertLessEqual(e1, s2)  # no overlaps

    def test_result_panel_isolate_and_stored_unchanged(self):
        table = {"game": "wheel", "entry_amount": 5000000}
        players = [
            {"user_id": 111, "slot": 1, "team": 1,
             "total_score": 12,
             "rounds": [{"score": 12,
                         "symbols_text": "7️⃣ 🍋 BAR"}]},
            {"user_id": 222, "slot": 2, "team": 2,
             "total_score": 29,
             "rounds": [{"score": 29,
                         "symbols_text": "BAR 7️⃣ 🍇"}]},
        ]
        text = services.result_text(
            table, players, {111: "سعید ساواکی", 222: "Mmd"},
            [222], 9000000, 1000000)
        self.assertIn(
            f"{LTR_ISOLATE}7️⃣ 🍋 {BAR_DISPLAY}{POP_ISOLATE}", text)
        self.assertIn(
            f"{LTR_ISOLATE}{BAR_DISPLAY} 7️⃣ 🍇{POP_ISOLATE}", text)
        self.assertIn("سعید ساواکی", text)  # names untouched
        self.assertEqual(players[0]["rounds"][0]["symbols_text"],
                         "7️⃣ 🍋 BAR")
        self.assertEqual(display_symbols_text(""), "")


if __name__ == "__main__":
    unittest.main()
