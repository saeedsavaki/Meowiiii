"""Table panel stickers must ALL stay premium (Saeed 2026-12-22
01:15 «ریدی توش که هیچ استیکری از میز پریمیوم نیست»).

The real table/result panel text is built with sample data and
every sticker in it must carry a custom_emoji entity, total
entities under Telegram's 100 ceiling, no overlaps. _edit_panel
must degrade stepwise (button icons -> mentions -> plain last
resort), never jump straight to entities=[].
"""
import asyncio
import unittest
from unittest.mock import patch

try:
    from app import services
    from app.handlers import (_edit_panel, _ents,
                              _log_stripped_custom_emoji,
                              _playing_table_keyboard, _table_keyboard)
    from app.premium import premium_entities
except Exception:  # full-suite runs stub redis/asyncpg before us
    services = None
    _edit_panel = _ents = _log_stripped_custom_emoji = None
    _playing_table_keyboard = _table_keyboard = premium_entities = None

TABLE = {"id": "t1", "status": "playing", "mode": "2",
         "game": "wheel", "prize": 20000000,
         "entry_amount": 10000000, "chat_id": -100,
         "table_message_id": 5}
PLAYERS = [
    {"user_id": 111, "slot": 1, "team": 1, "total_score": 57,
     "rounds": [{"score": 57, "symbols_text": "BAR 🍋 7️⃣"}]},
    {"user_id": 222, "slot": 2, "team": 2, "total_score": 25,
     "rounds": [{"score": 25, "symbols_text": "BAR 🍋 🍇"}]},
]
NAMES = {111: "سعید 🔥", 222: "علیرضا"}


def _kind(e):
    return str(getattr(e.type, "value", e.type))


def _frags(text, ents):
    raw = text.encode("utf-16-le")
    return [raw[e.offset * 2:(e.offset + e.length) * 2].decode(
        "utf-16-le") for e in ents]


@unittest.skipIf(services is None, "handlers deps stubbed")
class RealPanelEntities(unittest.TestCase):
    def _table_text(self):
        async def players(tid):
            return PLAYERS

        async def need(mode):
            return 2

        async def names(ids):
            return NAMES
        with patch.object(services.db, "get_players",
                          side_effect=players), \
                patch.object(services.db, "required_players",
                             side_effect=need), \
                patch.object(services, "_names", side_effect=names):
            return asyncio.run(services.table_text(TABLE))

    def _check(self, text):
        ents = _ents(text)
        self.assertLessEqual(len(ents), 100)
        premium = [e for e in ents if _kind(e) == "custom_emoji"]
        self.assertTrue(premium)
        # No overlaps, offsets inside the text (UTF-16 units).
        total16 = len(text.encode("utf-16-le")) // 2
        spans = sorted((e.offset, e.offset + e.length)
                       for e in ents)
        for start, end in spans:
            self.assertGreaterEqual(start, 0)
            self.assertLessEqual(end, total16)
        for (_, prev_end), (start, _) in zip(spans, spans[1:]):
            self.assertGreaterEqual(start, prev_end)
        frags = _frags(text, premium)
        for symbol in ("🍋", "🍇", "7️⃣", "🅱️", "🅰️", "®️"):
            self.assertIn(symbol, frags)
        return ents

    def test_table_panel_all_stickers_premium(self):
        text = self._table_text()
        ents = self._check(text)
        # Every premium-mapped sticker outside player names kept:
        # only the 🔥 inside the name is dropped (mention wins).
        self.assertEqual(
            len([e for e in ents if _kind(e) == "custom_emoji"]),
            len(premium_entities(text)) - 1)

    def test_result_panel_all_stickers_premium(self):
        text = services.result_text(
            {**TABLE, "status": "finished"}, PLAYERS, NAMES,
            [111], 18000000, 2000000)
        self._check(text)

    def test_button_icons_present(self):
        for kb in (_table_keyboard(TABLE),
                   _playing_table_keyboard(TABLE)):
            icons = [b.icon_custom_emoji_id
                     for row in kb.inline_keyboard for b in row]
            self.assertTrue(all(icons))


class _FakeBot:
    def __init__(self, errors, result=None):
        self.errors = list(errors)
        self.calls = []
        self.result = result

    async def edit_message_text(self, **kwargs):
        self.calls.append(kwargs)
        if self.errors:
            raise Exception(self.errors.pop(0))
        return self.result


class _Ctx:
    def __init__(self, bot):
        self.bot = bot


@unittest.skipIf(_edit_panel is None, "handlers deps stubbed")
class StepwiseDegradation(unittest.TestCase):
    TEXT = "🔥 میز 🎰\n1️⃣ سعید 🔥 🪙\nامتیاز: 57 | BAR 🍋 7️⃣"

    def _run(self, errors, keyboard=None):
        bot = _FakeBot(errors)
        ok = asyncio.run(_edit_panel(
            _Ctx(bot), 1, 2, self.TEXT,
            keyboard or _playing_table_keyboard(TABLE)))
        return ok, bot.calls

    def test_button_icon_error_keeps_text_premium(self):
        ok, calls = self._run(
            ["Bad Request: BUTTON_CUSTOM_EMOJI_INVALID"])
        self.assertTrue(ok)
        self.assertEqual(len(calls), 2)
        # Second call: text entities intact, icons stripped.
        self.assertTrue(any(_kind(e) == "custom_emoji"
                            for e in calls[1]["entities"]))
        icons = [b.icon_custom_emoji_id
                 for row in calls[1]["reply_markup"].inline_keyboard
                 for b in row]
        self.assertFalse(any(icons))

    def test_entity_error_drops_mentions_before_plain(self):
        text = services.MentionText(self.TEXT, [("سعید 🔥", 111)])
        bot = _FakeBot(["Bad Request: can't parse entities: x"] * 2)
        ok = asyncio.run(_edit_panel(
            _Ctx(bot), 1, 2, text, _playing_table_keyboard(TABLE)))
        self.assertTrue(ok)
        kinds = [[_kind(e) for e in c["entities"]]
                 for c in bot.calls]
        # full -> no-icons -> premium-only succeeds; never plain.
        self.assertEqual(len(bot.calls), 3)
        self.assertIn("custom_emoji", kinds[2])
        self.assertNotIn("text_mention", kinds[2])

    def test_plain_only_as_last_resort(self):
        ok, calls = self._run(
            ["Bad Request: ENTITY_BOUNDS_INVALID"] * 2)
        self.assertTrue(ok)
        self.assertEqual(calls[-1]["entities"], [])
        self.assertTrue(all(c["entities"] for c in calls[:-1]))

    def test_transient_retries_full_variant(self):
        ok, calls = self._run(["Flood control exceeded"])
        self.assertTrue(ok)
        self.assertEqual(len(calls), 2)
        self.assertEqual(
            len(calls[0]["entities"]), len(calls[1]["entities"]))


@unittest.skipIf(_ents is None, "handlers deps stubbed")
class StrippedDetection(unittest.TestCase):
    def test_logs_when_telegram_strips_custom_emoji(self):
        ents = _ents("🔥 🎰 🍋")

        class Msg:
            entities = []
        with self.assertLogs("meowie-bot-casino",
                             level="WARNING") as cm:
            _log_stripped_custom_emoji(Msg(), ents, 1, 2, "edit")
        self.assertIn("stripped custom emoji", cm.output[0])
        self.assertIn("sent=3", cm.output[0])


if __name__ == "__main__":
    unittest.main()
