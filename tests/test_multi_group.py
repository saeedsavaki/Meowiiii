"""New group only (Saeed, 2026-12-31).

The bot moved again, to group -1005798860911 (bare id
5798860911). Both previous groups (-1003428114847 and the old
«Meowie Gap» -1003884978618) are silent. Default is only the
new group, no host env change needed: a stale ALLOWED_CHAT_ID
or ALLOWED_CHAT_IDS on either previous group migrates itself,
ALLOWED_CHAT_IDS replaces the list, ALLOWED_CHAT_ID=0 = no lock.
Every gate (game, admin panel, leaderboard, welcome, auto-charge
from receipt, private table, anti-spam) uses the same list, the
old/foreign group is silent, and a manual-deposit approve/reject
notice goes only to the group the request came from.
"""
import os
import pathlib
import unittest
from unittest import mock

try:
    from app import handlers as _handlers  # noqa: F401
except Exception:  # deps missing; source-only tests still run
    _handlers = None

ROOT = pathlib.Path(__file__).resolve().parent.parent
HANDLERS = (ROOT / "app" / "handlers.py").read_text()
CONFIG = (ROOT / "app" / "config.py").read_text()

NEW = -1005798860911
OLD = -1003428114847
OLDER = -1003884978618


def _ids(env):
    from app.config import _allowed_chat_ids
    with mock.patch.dict(os.environ, env, clear=False):
        for key in ("ALLOWED_CHAT_ID", "ALLOWED_CHAT_IDS"):
            if key not in env:
                os.environ.pop(key, None)
        return _allowed_chat_ids()


class AllowedChatIds(unittest.TestCase):
    def test_default_only_new_group(self):
        self.assertEqual(_ids({}), (NEW,))

    def test_stale_old_group_env_migrates(self):
        self.assertEqual(
            _ids({"ALLOWED_CHAT_ID": str(OLD)}), (NEW,))
        self.assertEqual(
            _ids({"ALLOWED_CHAT_ID": str(OLDER)}), (NEW,))
        self.assertEqual(
            _ids({"ALLOWED_CHAT_IDS": f"{OLD},{OLDER}"}), (NEW,))
        self.assertEqual(
            _ids({"ALLOWED_CHAT_ID": "3428114847"}), (NEW,))

    def test_zero_means_no_lock(self):
        self.assertEqual(_ids({"ALLOWED_CHAT_ID": "0"}), ())
        self.assertEqual(_ids({"ALLOWED_CHAT_IDS": "0"}), ())

    def test_ids_list_replaces(self):
        self.assertEqual(
            _ids({"ALLOWED_CHAT_IDS": f"{NEW}, -100111",
                  "ALLOWED_CHAT_ID": str(OLD)}),
            (NEW, -100111))

    def test_settings_default(self):
        from app.config import settings
        self.assertEqual(settings.allowed_chat_ids, (NEW,))
        self.assertEqual(settings.allowed_chat_id, NEW)


class GroupGate(unittest.TestCase):
    def test_new_allowed_old_and_foreign_silent(self):
        from app.handlers import _chat_is_allowed
        self.assertTrue(_chat_is_allowed(NEW))
        self.assertFalse(_chat_is_allowed(OLD))
        self.assertFalse(_chat_is_allowed(OLDER))
        self.assertFalse(_chat_is_allowed(-1009999999999))

    def test_every_gate_uses_same_list(self):
        # game/player, admin, leaderboard, welcome x2, auto-charge,
        # private table, anti-spam — all through _chat_is_allowed.
        self.assertGreaterEqual(HANDLERS.count("_chat_is_allowed("), 9)
        self.assertNotIn("int(chat.id) != settings.allowed_chat_id",
                         HANDLERS)
        self.assertNotIn("int(msg.chat_id) != settings.allowed_chat_id",
                         HANDLERS)

    def test_manual_deposit_notice_only_origin_group(self):
        # Origin chat rides in the approve/reject callback and the
        # notice targets player + that group only.
        self.assertIn('f":{msg.chat_id}"', HANDLERS)
        seg = HANDLERS.split('data.startswith("admin:dep:")')[1]
        seg = seg.split('data in ("admin:refresh"')[0]
        self.assertIn("_origin", seg)
        self.assertNotIn("settings.allowed_chat_id", seg)


if __name__ == "__main__":
    unittest.main()
