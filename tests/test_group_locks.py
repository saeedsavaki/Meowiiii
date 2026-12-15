"""Group locks + mute/ban removed entirely (Saeed, 2026-12-15:
«اینارو حذف کن کلا» / «اینارو هم حذف کن»). No lock commands, no
locks panel, no سکوت/بن میویی commands. Forwarded Meowie bank
panels still reach on_text via the plain text handler.
"""
import pathlib
import unittest

APP = pathlib.Path(__file__).resolve().parent.parent / "app"
HANDLERS = (APP / "handlers.py").read_text()
MAIN = (APP / "main.py").read_text()


class LocksAndModerationRemoved(unittest.TestCase):
    def test_no_locks(self):
        self.assertNotIn("_LOCKS", HANDLERS)
        self.assertNotIn("on_lockable_media", HANDLERS)
        self.assertNotIn("admin:locks", HANDLERS)
        self.assertNotIn("on_lockable_media", MAIN)

    def test_no_mute_ban_commands(self):
        self.assertNotIn("_moderation_cmd", HANDLERS)
        self.assertNotIn("سکوت میویی", HANDLERS)
        self.assertNotIn("mute meowie", HANDLERS)


if __name__ == "__main__":
    unittest.main()
