"""Slot symbols read left-to-right like the reels (Saeed
2026-12-22 screenshots 01:25 and live test 01:29).

BAR had turned premium but rendered RAB, and the whole reel
sequence was reversed inside the RTL Persian panel: score 12
(reels 7 🍋 BAR) showed BAR 🍋 7, score 29 (BAR 7 🍇) showed
🍇 7 RAB. Wrapping the sequence in an LTR isolate
(U+2066..U+2069, commit 8bece64) had no effect on Saeed's
Android Telegram client — still reversed, BAR still RAB — so
display now writes the tokens in REVERSED logical order (BAR's
letters too: ®️🅰️🅱️) and the RTL rendering flips them back to
the visual reel order, BAR as B-A-R. Stored symbols_text is
untouched and premium entities keep correct UTF-16 offsets,
each BAR letter with its own premium id.
"""
import unittest

from app import services
from app.config import premium_emoji_id
from app.premium import premium_entities
from app.wheel import (BAR_DISPLAY, decode_slot,
                       display_symbols_text, score_line)

SLOT_IDS = {premium_emoji_id(c) for c in
            ("grape", "lemon", "seven", "bar_b", "bar_a", "bar_r")}


def _frags(text, ents):
    raw = text.encode("utf-16-le")
    return [raw[e.offset * 2:(e.offset + e.length) * 2].decode(
        "utf-16-le") for e in ents]


class SlotVisualOrder(unittest.TestCase):
    def test_score_12_and_29_reversed_logical_order(self):
        # Stored order is the reel order, left to right.
        self.assertEqual(decode_slot(12), ("7️⃣", "🍋", "BAR"))
        self.assertEqual(decode_slot(29), ("BAR", "7️⃣", "🍇"))
        # Logical text is reversed so RTL rendering shows the
        # reels left-to-right: 7 🍋 BAR and BAR 7 🍇 visually.
        self.assertEqual(BAR_DISPLAY, "®️🅰️🅱️")
        line12 = score_line(
            [{"score": 12, "symbols_text": "7️⃣ 🍋 BAR"}])
        self.assertIn(f"{BAR_DISPLAY} 🍋 7️⃣", line12)
        line29 = score_line(
            [{"score": 29, "symbols_text": "BAR 7️⃣ 🍇"}])
        self.assertIn(f"🍇 7️⃣ {BAR_DISPLAY}", line29)
        # No bidi control chars: they did nothing on Android.
        for line in (line12, line29):
            self.assertNotIn("⁦", line)
            self.assertNotIn("⁩", line)

    def test_premium_entities_offsets_and_letter_ids(self):
        text = ("🐱 امتیاز: 12 | "
                + display_symbols_text("7️⃣ 🍋 BAR") + "\n"
                + "🐱 امتیاز: 29 | "
                + display_symbols_text("BAR 7️⃣ 🍇"))
        ents = premium_entities(text)
        slot = [e for e in ents
                if str(e.custom_emoji_id) in SLOT_IDS]
        # Logical order is the reverse of the reels; BAR letters
        # sit ®️🅰️🅱️ so they render B-A-R, offsets exact.
        ordered = sorted(slot, key=lambda e: e.offset)
        self.assertEqual(
            _frags(text, ordered),
            ["®️", "🅰️", "🅱️", "🍋", "7️⃣",
             "🍇", "7️⃣", "®️", "🅰️", "🅱️"])
        # Each fallback carries its OWN letter's premium id.
        by_frag = {}
        for frag, ent in zip(_frags(text, ordered), ordered):
            by_frag.setdefault(frag, set()).add(
                str(ent.custom_emoji_id))
        self.assertEqual(by_frag["🅱️"],
                         {premium_emoji_id("bar_b")})
        self.assertEqual(by_frag["🅰️"],
                         {premium_emoji_id("bar_a")})
        self.assertEqual(by_frag["®️"],
                         {premium_emoji_id("bar_r")})
        spans = sorted((e.offset, e.offset + e.length)
                       for e in ents)
        for (s1, e1), (s2, _e2) in zip(spans, spans[1:]):
            self.assertLessEqual(e1, s2)  # no overlaps

    def test_result_panel_reversed_and_stored_unchanged(self):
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
        self.assertIn(f"{BAR_DISPLAY} 🍋 7️⃣", text)
        self.assertIn(f"🍇 7️⃣ {BAR_DISPLAY}", text)
        self.assertIn("سعید ساواکی", text)  # names untouched
        self.assertEqual(players[0]["rounds"][0]["symbols_text"],
                         "7️⃣ 🍋 BAR")
        self.assertEqual(display_symbols_text(""), "")
        # Other games keep logical order (no reel reversal).
        self.assertEqual(display_symbols_text("🪙 شیر"), "🪙 شیر")
        self.assertEqual(display_symbols_text("🎲 5"), "🎲 5")


if __name__ == "__main__":
    unittest.main()
