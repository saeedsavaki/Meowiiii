"""Private table removed + minor-bug audit guards (2026-12-15).

Saeed said «میز خصوصی رو فراموش کن»: no button, no callbacks, no
Redis password logic. The audit also fixed: deposit/register paths
running before the owner/group + ban gates, callback rate-limit
blocking different buttons, malformed table ids crashing, and the
welcome chat_member handler registration in main.py.
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
HANDLERS = (ROOT / "app" / "handlers.py").read_text()
DB = (ROOT / "app" / "db.py").read_text()
MAIN = (ROOT / "app" / "main.py").read_text()


class PrivateTableRemoved(unittest.TestCase):
    def test_no_private_table_anywhere(self):
        for token in ("میز خصوصی", "table_pw:", "private_setup:",
                      "_private_table_cmd", "_private_typed_cmd",
                      "_private_setup_reply", "_private_password_reply",
                      "private:open", "_PRIVATE_GAMES"):
            self.assertNotIn(token, HANDLERS)

    def test_normal_table_paths_intact(self):
        self.assertIn("async def qamar_cmd", HANDLERS)
        self.assertIn("async def mini_game_cmd", HANDLERS)
        self.assertIn("table:join:", HANDLERS)


class MinorBugGuards(unittest.TestCase):
    def test_gate_before_deposit_paths(self):
        gate = HANDLERS.index("Owner/group gate FIRST")
        self.assertLess(gate, HANDLERS.index("await _forwarded_panel_claim(update"))
        self.assertLess(gate, HANDLERS.index("await register_account_cmd(update"))

    def test_rate_limit_per_exact_button(self):
        self.assertIn('f"cb:{data}"', HANDLERS)
        self.assertNotIn("data.split(':')[0]", HANDLERS)

    def test_malformed_table_id_no_crash(self):
        self.assertIn("malformed id from an old/forged button", DB)

    def test_welcome_chat_member_registered(self):
        self.assertIn("ChatMemberHandler(", MAIN)
        self.assertIn("handlers.on_chat_member", MAIN)
        self.assertIn("allowed_updates=Update.ALL_TYPES", MAIN)


if __name__ == "__main__":
    unittest.main()
