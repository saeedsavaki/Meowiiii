"""Clickable player names (Saeed 2026-12-17, leaderboard screenshot):
every user/player name in a panel is a text_mention to their profile."""
import pathlib
import sys
import types
import unittest
from dataclasses import dataclass

for _m in ("asyncpg", "redis", "dotenv"):
    sys.modules.setdefault(_m, types.ModuleType(_m))
sys.modules["dotenv"].load_dotenv = lambda *a, **k: None

try:
    import telegram  # noqa: F401
except ImportError:
    @dataclass
    class _ME:
        type: str
        offset: int
        length: int
        custom_emoji_id: str = ""
        user: object = None

    @dataclass
    class _User:
        id: int
        first_name: str
        is_bot: bool = False

    _tg = types.ModuleType("telegram")
    _tg.MessageEntity = _ME
    _tg.User = _User
    sys.modules["telegram"] = _tg

from app import services  # noqa: E402
from app.premium import mention_entities  # noqa: E402

ROWS = [
    {"telegram_id": 11, "first_name": "TAHA_Samy", "balance": 5,
     "total_won": 9, "wins": 3, "games": 7, "volume": 20, "entries": 4},
    {"telegram_id": 22, "first_name": "سعید", "balance": 4,
     "total_won": 8, "wins": 2, "games": 6, "volume": 15, "entries": 3},
]


def covered(text, ents):
    raw = text.encode("utf-16-le")
    return [raw[e.offset * 2:(e.offset + e.length) * 2].decode("utf-16-le")
            for e in ents]


class MentionNames(unittest.TestCase):
    def test_leaderboard_names_clickable(self):
        for fn in (services.leaderboard_winners_text,
                   services.leaderboard_games_text,
                   services.leaderboard_rich_text,
                   services.leaderboard_whales_text):
            text = fn(ROWS)
            ents = mention_entities(text)
            self.assertEqual([e.type for e in ents],
                             ["text_mention", "text_mention"])
            self.assertEqual([e.user.id for e in ents], [11, 22])
            self.assertEqual(covered(text, ents), ["TAHA_Samy", "سعید"])

    def test_result_names_repeat_winner_loser(self):
        table = {"game": "wheel", "mode": "2", "entry_amount": 10}
        players = [{"user_id": 11, "slot": 1, "total_score": 9, "rounds": []},
                   {"user_id": 22, "slot": 2, "total_score": 54, "rounds": []}]
        text = services.result_text(table, players,
                                    {11: "TAHA", 22: "سعید"}, [22], 18, 2)
        ents = mention_entities(text)
        self.assertEqual([e.user.id for e in ents], [11, 22, 22, 11])
        self.assertEqual(covered(text, ents),
                         ["TAHA", "سعید", "سعید", "TAHA"])

    def test_profile_transfer_tickets_admin(self):
        st = {"telegram_id": 11, "first_name": "TAHA", "username": None,
              "balance": 1, "rank": 1, "bank_account": None, "played": 0,
              "finished": 0, "wins": 0, "losses": 0, "wagered": 0, "won": 0,
              "biggest_win": 0, "deposits": 0, "deposit_count": 0,
              "withdrawn": 0, "withdraw_count": 0, "sent": 0, "received": 0,
              "per_game": {}}
        for text in (services.profile_text(st),
                     services.transfer_done_text("TAHA", 10, 1, 11, 5,
                                                 recipient_id=11),
                     services.tickets_text([{"id": 1, "user_id": 11,
                                             "first_name": "TAHA",
                                             "username": None,
                                             "message": "سلام"}]),
                     ):
            ents = mention_entities(text)
            self.assertTrue(ents, text)
            self.assertEqual(ents[0].user.id, 11)
            self.assertEqual(covered(text, ents)[0], "TAHA")
        # Saeed 2026-12-22: transfer panel says «موجودی جدیدت»,
        # not «حساب جدیدت».
        done = services.transfer_done_text("TAHA", 10, 1, 11, 5,
                                           recipient_id=11)
        self.assertIn("موجودی جدیدت:", done)
        self.assertNotIn("حساب جدیدت", done)
        top = services.admin_top_text(ROWS)
        self.assertEqual(covered(top, mention_entities(top)),
                         ["TAHA_Samy", "سعید"])

    def test_handlers_ents_includes_mentions(self):
        src = (pathlib.Path(__file__).resolve().parent.parent
               / "app" / "handlers.py").read_text()
        self.assertIn("mention_entities(text, mentions)", src)


if __name__ == "__main__":
    unittest.main()
