"""Finished-table result panel (Saeed, 2026-12-17 ~15:47 Tehran).

Photo layout, title per Saeed 2026-12-18 msg 2280: «قمار ( دارت )
با موفقیت به اتمام رسید🎯» (each game's own emoji), then
«مبلغ ورودی / مبلغ دریافتی / حق واسطه», numbered players with
«امتیاز: N | نمادها», ending «میوخلی که برنده شد» / «پیشی نوب
بازنده». Saeed 2026-12-18: the result edits the SAME main table
panel; finishing must not send a new panel.
"""
import pathlib
import sys
import types
import unittest

for _m in ("asyncpg", "redis", "dotenv"):
    sys.modules.setdefault(_m, types.ModuleType(_m))
sys.modules["dotenv"].load_dotenv = lambda *a, **k: None

from app import services  # noqa: E402

# premium.py needs telegram.MessageEntity; stub it when absent.
try:
    import telegram  # noqa: F401
except ImportError:
    from dataclasses import dataclass

    @dataclass
    class _ME:
        type: str
        offset: int
        length: int
        custom_emoji_id: str = ""

    _tg = types.ModuleType("telegram")
    _tg.MessageEntity = _ME
    sys.modules["telegram"] = _tg
from app.premium import premium_entities  # noqa: E402

HANDLERS = (pathlib.Path(__file__).resolve().parent.parent
            / "app" / "handlers.py").read_text()

TABLE = {"game": "wheel", "mode": "2", "entry_amount": 10_000_000}
PLAYERS = [
    {"user_id": 1, "slot": 1, "total_score": 9,
     "rounds": [{"score": 9, "symbols_text": "BAR 🍋 BAR"}]},
    {"user_id": 2, "slot": 2, "total_score": 54,
     "rounds": [{"score": 54, "symbols_text": "7️⃣ 🍇 🍇"}]},
]
NAMES = {1: "MOBI", 2: "Roham"}


class ResultPanel(unittest.TestCase):
    def test_photo_layout(self):
        txt = services.result_text(
            TABLE, PLAYERS, NAMES, [2], 18_000_000, 2_000_000)
        self.assertIn(
            "قمار ( گردونه شانس ) با موفقیت به اتمام رسید🎰", txt)
        self.assertNotIn("نتیجه قمار", txt)
        self.assertNotIn("با موفقیت ساخته شد", txt)
        self.assertIn("مبلغ ورودی: 10,000,000 میوپوینت", txt)
        self.assertIn("مبلغ دریافتی: 18,000,000 میوپوینت", txt)
        self.assertIn("حق واسطه: 2,000,000 میوپوینت", txt)
        self.assertIn("1️⃣ بازیکن: MOBI", txt)
        # Reel sequence in reversed logical order (BAR letters
        # ®️🅰️🅱️) so the RTL panel renders it left-to-right
        # like the reels; an LTR isolate did nothing on Saeed's
        # Android Telegram (live test 2026-12-22 01:29).
        self.assertIn(
            "امتیاز: 9 | ®️🅰️🅱️ 🍋 ®️🅰️🅱️", txt)
        self.assertIn("2️⃣ بازیکن: Roham", txt)
        self.assertIn("امتیاز: 54 | 🍇 🍇 7️⃣", txt)
        self.assertIn("👑 میوخلی که برنده شد: Roham", txt)
        self.assertIn("پیشی نوب بازنده؛ MOBI", txt)

    def test_title_per_game_with_own_emoji(self):
        # Saeed 2026-12-18 msg 2280: every game titled
        # «قمار ( اسم بازی ) با موفقیت به اتمام رسید» + its emoji.
        expected = {
            "wheel": "قمار ( گردونه شانس ) با موفقیت به اتمام رسید🎰",
            "dice": "قمار ( تاس ) با موفقیت به اتمام رسید🎲",
            "bowling": "قمار ( بولینگ ) با موفقیت به اتمام رسید🎳",
            "basketball": "قمار ( بسکتبال ) با موفقیت به اتمام رسید🏀",
            "dart": "قمار ( دارت ) با موفقیت به اتمام رسید🎯",
            "coin": "قمار ( شیر یا خط ) با موفقیت به اتمام رسید🪙",
        }
        for game, title in expected.items():
            txt = services.result_text(
                {**TABLE, "game": game}, PLAYERS, NAMES, [2],
                18_000_000, 2_000_000)
            self.assertTrue(txt.startswith(title), (game, txt[:60]))

    def test_tie_refund_no_winner_loser(self):
        txt = services.result_text(TABLE, PLAYERS, NAMES, [], 0, 0)
        self.assertIn("مساوی شد؛ مبلغ ورودی به همه بازیکنان برگشت", txt)
        self.assertNotIn("میوخلی که برنده شد", txt)
        self.assertNotIn("پیشی نوب بازنده", txt)

    def test_all_emojis_premium(self):
        # Saeed 2026-12-17 msg 1994: «استیکر هاشم که پریمیوم باشن
        # استیکر هایی که قبلا بهت داده بودم» — every emoji in the
        # withdraw + result panels must carry a premium entity.
        result = services.result_text(
            TABLE, PLAYERS, NAMES, [2], 18_000_000, 2_000_000)
        withdraw = services.withdraw_text("100030009000", 0, "250000")
        self.assertEqual(len(premium_entities(withdraw)), 7)
        self.assertEqual(len(premium_entities(result)), 20)
        for ent in premium_entities(withdraw) + premium_entities(result):
            self.assertTrue(ent.custom_emoji_id)

    def test_profile_panel_all_premium_within_telegram_cap(self):
        # Saeed 2026-12-17 screenshot: per-game stats stickers and
        # the tail of the last divider rendered plain. Cause:
        # Telegram renders max 50 custom-emoji entities/message and
        # the profile panel had ~67 (4 dividers x 10). Worst case
        # (all 6 games played) must now fit, every emoji premium.
        st = dict(first_name="x", telegram_id=1, balance=51_000_000,
                  rank=1, bank_account="1", played=10, finished=5,
                  wins=4, losses=1, wagered=59_000_000, won=36_000_000,
                  biggest_win=9_000_000, deposits=85_000_000,
                  deposit_count=12, withdrawn=0, withdraw_count=0,
                  sent=40_000_000, received=0,
                  per_game={g: (1, 1) for g in (
                      "bowling", "coin", "dart", "dice", "wheel",
                      "basketball")})
        txt = services.profile_text(st)
        ents = premium_entities(txt)
        self.assertLessEqual(len(ents), 50)
        # No emoji dropped: entities cover every mapped emoji char.
        self.assertEqual(len(ents), 49)
        raw = txt.encode("utf-16-le")
        covered = [raw[e.offset * 2:(e.offset + e.length) * 2]
                   .decode("utf-16-le") for e in ents]
        self.assertEqual(covered.count("➖"), 20)
        for game_emoji in ("🎳", "🪙", "🎯", "🎲", "🎰", "🏀"):
            self.assertIn(game_emoji, covered)

    def test_rules_panel_all_premium_within_telegram_cap(self):
        # Saeed 2026-12-17 msgs 2020/2022: rules bullets were ugly
        # identical red balls and tail lines/stickers plain (94
        # entities > Telegram's 50 cap). Now 48 (private-table +
        # register-account lines 2026-12-17, support + one-table lines 2026-12-18), all premium.
        txt = services.RULES_TEXT
        self.assertNotIn("▶️", txt)
        ents = premium_entities(txt)
        self.assertEqual(len(ents), 48)
        raw = txt.encode("utf-16-le")
        covered = [raw[e.offset * 2:(e.offset + e.length) * 2]
                   .decode("utf-16-le") for e in ents]
        self.assertEqual(covered.count("➖"), 10)
        # His six sent stickers rotate as bullets (msgs 2020/2025),
        # each with its exact custom_emoji_id, none identical-run.
        bullet_ids = [e.custom_emoji_id for e in ents
                      if e.custom_emoji_id in {
                          "6037086549009506161", "5823294866699853697",
                          "5821325761633591394", "5823424033546313566",
                          "5821287283021587934", "6039597777732773463"}]
        self.assertEqual(len(bullet_ids), 26)
        self.assertEqual(len(set(bullet_ids)), 6)
        for sticker in ("✍️", "🎰", "🏆", "🎲", "🏦", "💸", "🔒"):
            self.assertIn(sticker, covered)

    def test_money_sticker_is_saeeds_sent_pick(self):
        # Saeed 2026-12-22 sent the new premium money sticker id
        # for every money spot.
        for txt in ("💰", "💸", "💲"):
            ents = premium_entities(txt)
            self.assertEqual([e.custom_emoji_id for e in ents],
                             ["5990020519263477551"])

    def test_lock_sticker_is_saeeds_sent_pick(self):
        # Saeed 2026-12-17 msg 2032: «🗝 اینم برای استیکر قفل».
        for txt in ("🔒", "🗝"):
            ents = premium_entities(txt)
            self.assertEqual([e.custom_emoji_id for e in ents],
                             ["6012628067468451853"])

    def test_bank_sticker_is_saeeds_sent_pick(self):
        # Saeed 2026-12-22 asked for the previous premium bank
        # sticker back beside «بانک».
        ents = premium_entities("🏦")
        self.assertEqual([e.custom_emoji_id for e in ents],
                         ["5859667780793539624"])

    def test_premium_cap_prioritises_stickers_over_divider(self):
        # Long panels (rules/history) exceed 50 entities: stickers
        # must win the budget, divider segments fill the rest.
        txt = "➖" * 60 + "👑🎲🎰"
        ents = premium_entities(txt)
        self.assertEqual(len(ents), 50)
        raw = txt.encode("utf-16-le")
        covered = [raw[e.offset * 2:(e.offset + e.length) * 2]
                   .decode("utf-16-le") for e in ents]
        self.assertEqual(covered[-3:], ["👑", "🎲", "🎰"])
        self.assertEqual(covered.count("➖"), 47)

    def test_result_edits_same_main_panel(self):
        seg = HANDLERS.split("async def _announce_result(")[1]
        seg = seg.split("async def _finish_game(")[0]
        # Primary path: edit the main panel with the result text.
        self.assertIn("_refresh_table(context, fresh, extra_text=text)", seg)
        self.assertIn("services.result_text(", HANDLERS)

    def test_result_replaces_table_not_appended_below_it(self):
        # Saeed 2026-12-18 msg 2285: forwarded bowling tie panel
        # showed «میز بولینگ تمام شد» + players, divider, then the
        # result — duplicated. Result must replace the panel.
        seg = HANDLERS.split("async def _refresh_table(")[1]
        seg = seg.split("async def _on_join(")[0]
        self.assertIn("ttext = extra_text", seg)
        self.assertNotIn("{ttext}\\n➖", seg)


if __name__ == "__main__":
    unittest.main()
