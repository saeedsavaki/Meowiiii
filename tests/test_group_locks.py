"""Group locks (Saeed, 2026-12-15): بستن چت همه / قفل گروه،
قفل استیکر/گیف/عکس/ویدیو/فوروارد with بازکردن قفل … unlocks.
Admin/owner only, allowed group only; forwarded Meowie bank
panels stay exempt so deposit crediting keeps working.
"""
import pathlib
import unittest

APP = pathlib.Path(__file__).resolve().parent.parent / "app"
HANDLERS = (APP / "handlers.py").read_text()
MAIN = (APP / "main.py").read_text()


class GroupLocks(unittest.TestCase):
    def test_lock_commands(self):
        for label in ("گروه", "استیکر", "گیف", "عکس", "ویدیو", "فوروارد", "ویس"):
            self.assertIn(f'"{label}"', HANDLERS)
        self.assertIn('"بستن چت همه میویی": ("group", True)', HANDLERS)
        self.assertIn('f"قفل {_label} میویی"', HANDLERS)
        self.assertIn('f"بازکردن قفل {_label} میویی"', HANDLERS)
        self.assertIn("async def _lock_cmd", HANDLERS)
        self.assertIn("await _lock_cmd(update, context)", HANDLERS)

    def test_group_lock_permissions(self):
        self.assertIn("set_chat_permissions", HANDLERS)
        self.assertIn("ChatPermissions(can_send_messages=False)", HANDLERS)

    def test_media_lock_handler_registered(self):
        self.assertIn("async def on_lockable_media", HANDLERS)
        self.assertIn("filters.Sticker.ALL", MAIN)
        self.assertIn("filters.ANIMATION", MAIN)
        self.assertIn("filters.PHOTO", MAIN)
        self.assertIn("filters.VIDEO", MAIN)
        self.assertIn("filters.FORWARDED", MAIN)
        self.assertIn("filters.VOICE", MAIN)
        self.assertIn("handlers.on_lockable_media", MAIN)

    def test_bank_panel_forward_exempt(self):
        self.assertIn("bank_bot_usernames", HANDLERS.split(
            "async def on_lockable_media")[1].split("async def ")[0])


if __name__ == "__main__":
    unittest.main()
