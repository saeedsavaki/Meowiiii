"""Slot stickers stay premium (Saeed 2026-12-22).

«استیکر های اسلات پریمیوم بودن ولی ساده شدن» — two causes:
1. premium_entities kept the first 50 entities in text order, so
   on a long panel the slot symbols at the END were dropped.
2. _edit_panel retried ANY failed edit with entities=[], so one
   transient/entity error stripped every premium sticker.
_ents also had no total cap and let premium entities overlap
mention spans, which Telegram can reject outright.
"""
import asyncio
import unittest

from app.premium import MAX_CUSTOM_EMOJI_ENTITIES, premium_entities

try:
    from app.handlers import MAX_ENTITIES, _edit_panel, _ents
except Exception:  # full-suite runs stub redis/asyncpg before us
    MAX_ENTITIES = _edit_panel = _ents = None


def _slot_offsets(text):
    raw = text.encode("utf-16-le")
    out = []
    for e in premium_entities(text):
        frag = raw[e.offset * 2:(e.offset + e.length) * 2].decode(
            "utf-16-le")
        if frag in ("🍇", "🍋", "7️⃣", "🅱️", "🅰️", "®️"):
            out.append(frag)
    return out


class SlotPriorityUnderCap(unittest.TestCase):
    def test_long_panel_slot_symbols_at_end_survive(self):
        text = "🔥 " * 60 + "امتیاز: 57 | 🍋 7️⃣ 🅱️🅰️®️ 🍇"
        ents = premium_entities(text)
        self.assertEqual(len(ents), MAX_CUSTOM_EMOJI_ENTITIES)
        self.assertEqual(
            sorted(_slot_offsets(text)),
            sorted(["🍋", "7️⃣", "🅱️", "🅰️", "®️", "🍇"]))

    def test_result_panel_slot_symbols_premium(self):
        text = ("قمار ( گردونه شانس ) با موفقیت به اتمام رسید🎰\n"
                "🐱 امتیاز: 57 | 🍋 7️⃣ 🅱️🅰️®️\n"
                "🐱 امتیاز: 22 | 🍇🍇🍇")
        self.assertEqual(
            sorted(_slot_offsets(text)),
            sorted(["🍋", "7️⃣", "🅱️", "🅰️", "®️", "🍇", "🍇", "🍇"]))


@unittest.skipIf(_ents is None, 'handlers deps stubbed by earlier tests')
class EntsCapAndOverlap(unittest.TestCase):
    def test_total_cap(self):
        text = " ".join(f"user{i}" for i in range(150))
        mentions = [(f"user{i}", 1000 + i) for i in range(150)]
        self.assertLessEqual(len(_ents(text, mentions=mentions)),
                             MAX_ENTITIES)

    def test_premium_inside_mention_dropped_slot_kept(self):
        # Player name carries a mapped emoji; its premium entity
        # would overlap the text_mention. The slot symbol in the
        # score line must stay premium.
        text = "1️⃣ بازیکن: 🔥علی\n🐱 امتیاز: 22 | 🍇🍇🍇"
        ents = _ents(text, mentions=[("🔥علی", 42)])
        kinds = [e.type for e in ents]
        self.assertIn("text_mention", kinds)
        raw = text.encode("utf-16-le")
        frags = [raw[e.offset * 2:(e.offset + e.length) * 2].decode(
            "utf-16-le") for e in ents if e.type == "custom_emoji"]
        self.assertNotIn("🔥", frags)
        self.assertEqual(frags.count("🍇"), 3)


class _FakeBot:
    def __init__(self, errors):
        self.errors = list(errors)
        self.calls = []

    async def edit_message_text(self, **kwargs):
        self.calls.append(kwargs)
        if self.errors:
            raise Exception(self.errors.pop(0))


class _Ctx:
    def __init__(self, bot):
        self.bot = bot


@unittest.skipIf(_edit_panel is None, 'handlers deps stubbed by earlier tests')
class EditPanelRetry(unittest.TestCase):
    TEXT = "🐱 امتیاز: 57 | 🍋 7️⃣ BAR"

    def _run(self, errors):
        bot = _FakeBot(errors)
        ok = asyncio.run(_edit_panel(_Ctx(bot), 1, 2, self.TEXT))
        return ok, bot.calls

    def test_transient_error_retries_with_premium(self):
        ok, calls = self._run(["Flood control exceeded"])
        self.assertTrue(ok)
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[1]["entities"])  # premium kept

    def test_entity_error_retries_plain(self):
        ok, calls = self._run(["Bad Request: ENTITY_BOUNDS_INVALID"])
        self.assertTrue(ok)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1]["entities"], [])

    def test_panel_gone_returns_false_for_fresh_premium(self):
        ok, calls = self._run(
            ["Bad Request: message to edit not found"])
        self.assertFalse(ok)
        self.assertEqual(len(calls), 1)  # no plain retry


if __name__ == "__main__":
    unittest.main()
