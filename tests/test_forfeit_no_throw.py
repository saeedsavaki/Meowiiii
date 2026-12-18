"""Forfeit-on-no-throw (Saeed, 2026-12-18 msg 2467 «اره تاییده»).

Playing table expires: thrower wins 90% of pot if opponent never
threw; neither throws = refund all; private multi: non-throwers
forfeit, winner among throwers. Settlement is atomic in db.
"""
import pathlib
import sys
import types
import unittest

for _m in ("asyncpg", "redis", "dotenv"):
    sys.modules.setdefault(_m, types.ModuleType(_m))
sys.modules["dotenv"].load_dotenv = lambda *a, **k: None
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

from app import rules, services  # noqa: E402
from app.wheel import forfeit_winners  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB = (ROOT / "app" / "db.py").read_text()
MAIN = (ROOT / "app" / "main.py").read_text()


def P(uid, score=0, threw=True, team=1, slot=None):
    return {"user_id": uid, "total_score": score, "team": team,
            "slot": slot or uid,
            "rounds": [{"score": score}] if threw else []}


class ForfeitWinners(unittest.TestCase):
    def test_1v1_thrower_wins(self):
        w = forfeit_winners([P(1, 5), P(2, threw=False)], "2")
        self.assertEqual([p["user_id"] for p in w], [1])

    def test_neither_throws_refund(self):
        self.assertEqual(
            forfeit_winners([P(1, threw=False), P(2, threw=False)], "2"),
            [])

    def test_all_threw_not_forfeit(self):
        self.assertEqual(forfeit_winners([P(1, 5), P(2, 9)], "2"), [])

    def test_private_multi_best_thrower_wins(self):
        players = [P(1, 5), P(2, 9), P(3, threw=False)]
        w = forfeit_winners(players, "3")
        self.assertEqual([p["user_id"] for p in w], [2])

    def test_tie_among_throwers_splits_not_refund(self):
        players = [P(1, 9), P(2, 9), P(3, threw=False)]
        w = forfeit_winners(players, "3")
        self.assertEqual([p["user_id"] for p in w], [1, 2])
        each, commission = rules.payout_split(30_000_000, 10, len(w))
        self.assertEqual(each * 2 + commission, 30_000_000)
        self.assertEqual(each, 13_500_000)

    def test_2v2_non_thrower_not_paid(self):
        # Team 1 wins on player 1's score; teammate 2 never threw.
        players = [P(1, 20, team=1), P(2, threw=False, team=1),
                   P(3, 5, team=2), P(4, 5, team=2)]
        w = forfeit_winners(players, "2v2")
        self.assertEqual([p["user_id"] for p in w], [1])

    def test_2v2_team_tie_pays_throwers_only(self):
        players = [P(1, 10, team=1), P(2, threw=False, team=1),
                   P(3, 10, team=2), P(4, threw=False, team=2)]
        w = forfeit_winners(players, "2v2")
        self.assertEqual([p["user_id"] for p in w], [1, 3])

    def test_payout_90_10_exact(self):
        each, commission = rules.payout_split(20_000_000, 10, 1)
        self.assertEqual((each, commission), (18_000_000, 2_000_000))


class AtomicSettleWiring(unittest.TestCase):
    def test_settle_locks_and_flips_status(self):
        self.assertIn("async def settle_expired_table_atomic", DB)
        body = DB.split("async def settle_expired_table_atomic")[1]
        self.assertIn("FOR UPDATE", body)
        self.assertIn("forfeit_winners(players", body)
        self.assertIn("status = 'finished'", body)
        self.assertIn("status = 'expired'", body)
        self.assertIn("rules.payout_split", body)

    def test_expiry_job_uses_settle_and_same_panel(self):
        self.assertIn("settle_expired_table_atomic", MAIN)
        self.assertIn("result_text", MAIN)
        self.assertIn("edit_message_text", MAIN)
        self.assertNotIn("refund_table_atomic(\n            table", MAIN)

    def test_late_throw_guards(self):
        # record_spin refuses non-playing tables; set_player_score
        # only records while the table is still playing.
        self.assertIn('table["status"] != "playing"', DB)
        self.assertIn("AND t.status = 'playing'", DB)

    def test_user_texts_state_forfeit(self):
        self.assertIn("ورودیت می‌سوزه", services.RULES_TEXT)
        self.assertIn("تا پایان 300 ثانیه پرتاب نکنی", services.RULES_TEXT)
        self.assertIn("برنده از بین پرتاب‌کرده‌ها", services.RULES_TEXT)
        self.assertIn("فقط سر یک میز فعال", services.RULES_TEXT)
        src = (ROOT / "app" / "services.py").read_text()
        self.assertIn("اگه حریف پرتاب کنه و تو نکنی، ورودیت می‌سوزه", src)


if __name__ == "__main__":
    unittest.main()
