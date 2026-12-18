"""Copy-emoji button under a started table (Saeed 2026-12-18 msg 2394).

«وقتی میز قمار شروع میشه و بازیکن ها عضو شدن تو میز ی دکمه پایین
میز براشون بیاد کپی ایموجی 🎰 ... برای هر بازی ایموجی خودش رو
دکمه پایین بیاد و برای بازیکن ها وقتی کپی میکنن ایموجی ساده
براشون بیاد تو کلیپ بردشون ولی رو دکمه پریمیوم باشه»

So: playing table -> «کپی ایموجی» button whose icon is the game's
premium emoji and whose copy_text is ONLY the plain game emoji.
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
HANDLERS = (ROOT / "app" / "handlers.py").read_text(encoding="utf-8")
SERVICES = (ROOT / "app" / "services.py").read_text(encoding="utf-8")
CONFIG = (ROOT / "app" / "config.py").read_text(encoding="utf-8")

GAMES = (("wheel", "🎰"), ("dice", "🎲"), ("bowling", "🎳"),
         ("basketball", "🏀"), ("dart", "🎯"))


class CopyEmojiButton(unittest.TestCase):
    def test_playing_keyboard_has_copy_button(self):
        seg = HANDLERS.split("def _playing_table_keyboard")[1].split(
            "async def _send_table")[0]
        # plain emoji to clipboard, premium icon = game concept,
        # label carries no plain emoji of its own
        self.assertIn('_copy_btn("کپی ایموجی", plain', seg)
        self.assertIn("emoji=game", seg)
        self.assertIn("services.GAME_EMOJI.get(game)", seg)
        for _game, emoji in GAMES:
            self.assertNotIn(f'"کپی ایموجی {emoji}"', seg)
        # close-table button stays under it
        self.assertIn("بستن میز", seg)

    def test_refresh_uses_it_only_when_playing(self):
        seg = HANDLERS.split("async def _refresh_table")[1].split(
            "async def _on_join")[0]
        self.assertIn('table["status"] == "playing"', seg)
        self.assertIn("keyboard = _playing_table_keyboard(table)", seg)
        # open tables keep join/cancel only
        self.assertIn("keyboard = _table_keyboard(table)", seg)

    def test_every_game_has_plain_and_premium_emoji(self):
        for game, emoji in GAMES:
            self.assertIn(f'"{game}": "{emoji}"', SERVICES)
            # premium id configured for the same concept name
            self.assertIn(f"emoji_{game}: str = os.getenv(", CONFIG)

    def test_coin_gets_no_copy_button(self):
        # coin auto-flips; it is not in GAME_EMOJI, so plain is None
        game_emoji = SERVICES.split("GAME_EMOJI = {")[1].split("}")[0]
        self.assertNotIn("coin", game_emoji)


if __name__ == "__main__":
    unittest.main()
