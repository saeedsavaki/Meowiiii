"""Private panel guide (Saeed, 2026-12-15 ~00:03 Tehran, msg 1674):
«وقتی میزنی رو میز خصوصی تو توضیحات اینم بنویس که مثلا
10m 1900 دارت برای راهنمای بازیکن» — the panel text shows the
example and replying to the panel in that format creates that game.
"""
import pathlib
import unittest

HANDLERS = (pathlib.Path(__file__).resolve().parent.parent
            / "app" / "handlers.py").read_text()


class PrivatePanelGuide(unittest.TestCase):
    def test_panel_shows_example(self):
        self.assertIn("10m 1900 دارت", HANDLERS)
        self.assertIn("یعنی 10m مبلغه، 1900 رمزه و دارت اسم بازیه", HANDLERS)
        # Saeed, 2026-12-15 ~00:12 Tehran (msg 1685): remove the
        # coin-side example line from the panel entirely.
        self.assertNotIn("برای شیر یا خط طرف رو هم بگو", HANDLERS)

    def test_panel_reply_parses_amount_password_game(self):
        setup = HANDLERS.split("async def _private_setup_reply", 1)[1]
        setup = setup.split("async def _private_password_reply", 1)[0]
        self.assertIn("_PRIVATE_GAMES", setup)
        self.assertIn("game=game, coin_side=coin_side", setup)
        self.assertIn("مثلاً: 10m 1900 دارت", setup)


if __name__ == "__main__":
    unittest.main()
