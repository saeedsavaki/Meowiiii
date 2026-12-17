"""Finished-table result panel (Saeed, 2026-12-17 ~15:47 Tehran).

Photo layout: «قمار جدید (گردونه شانس) با موفقیت ساخته شد 🎰 /
مبلغ ورودی / مبلغ دریافتی / حق واسطه», numbered players with
«امتیاز: N | نمادها», ending «میوخلی که برنده شد» / «پیشی نوب
بازنده». And «بالا بیاد»: the result is a NEW message, not only
an edit of the old panel.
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
            "قمار جدید (گردونه شانس) با موفقیت ساخته شد 🎰", txt)
        self.assertIn("مبلغ ورودی: 10,000,000 میوپوینت", txt)
        self.assertIn("مبلغ دریافتی: 18,000,000 میوپوینت", txt)
        self.assertIn("حق واسطه: 2,000,000 میوپوینت", txt)
        self.assertIn("1️⃣ بازیکن: MOBI", txt)
        self.assertIn("امتیاز: 9 | BAR 🍋 BAR", txt)
        self.assertIn("2️⃣ بازیکن: Roham", txt)
        self.assertIn("امتیاز: 54 | 7️⃣ 🍇 🍇", txt)
        self.assertIn("👑 میوخلی که برنده شد: Roham", txt)
        self.assertIn("پیشی نوب بازنده؛ MOBI", txt)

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

    def test_result_pops_up_as_new_message(self):
        seg = HANDLERS.split("async def _announce_result(")[1]
        seg = seg.split("async def _finish_game(")[0]
        self.assertIn("context.bot.send_message(", seg)
        self.assertIn("services.result_text(", HANDLERS)


if __name__ == "__main__":
    unittest.main()
