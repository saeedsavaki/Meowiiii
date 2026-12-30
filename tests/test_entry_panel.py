"""Entry panel first (Saeed, 2026-12-17 ~16:14 Tehran, screenshot).

Bare «قمار» / «کازینو» opens the «کازینو میویی» entry panel with
ONE full-width button. The button is «🎮 همه بازی‌ها» (premium game
icon), not just the slot wheel, and tapping it edits the same
panel into the full menu. The «گردونه شانس» line is replaced by
«🎮 همه بازی‌های کازینو» with the all-games sticker beside it.
"""
import importlib.util
import pathlib
import unittest

HAS_DEPS = all(importlib.util.find_spec(m)
               for m in ("telegram", "asyncpg", "redis", "dotenv"))
ROOT = pathlib.Path(__file__).resolve().parent.parent
HANDLERS = (ROOT / "app" / "handlers.py").read_text()


class EntryPanel(unittest.TestCase):
    def test_bare_trigger_opens_entry_not_menu(self):
        seg = HANDLERS.split("async def qamar_cmd")[1]
        seg = seg.split("chat_id = update.effective_chat.id")[0]
        self.assertIn("services.ENTRY_TEXT", seg)
        self.assertIn("_entry_keyboard()", seg)
        self.assertNotIn("_menu_keyboard()", seg)

    def test_all_games_button_square(self):
        # Saeed 2026-12-18 msg 2215: «نه خوشم نیومد برگرده به
        # حالت قبلی» — 3x2 six-game grid removed, back to the
        # previous single full-width green «🎮 همه بازی‌ها».
        seg = HANDLERS.split("def _entry_keyboard")[1]
        seg = seg.split("def _menu_keyboard")[0]
        self.assertIn('_btn("🎮 همه بازی‌ها", "menu:all"', seg)
        self.assertIn('emoji="game"', seg)
        for btn in ('"game:bowling"', '"game:dart"',
                    '"game:basketball"', '"game:dice"',
                    '"wheel:open"', '"game:coin"'):
            self.assertNotIn(btn, seg)
        self.assertEqual(seg.count("_btn("), 1)

    def test_coin_flip_button_uses_saeeds_coin(self):
        # Saeed 2026-12-18 msg 2146: «دکمه شیر یا خط هم بشه این»
        # with premium 🪙 6012360486710943087 — menu button only,
        # the general coin elsewhere is unchanged.
        config = (ROOT / "app" / "config.py").read_text()
        self.assertIn('"6012360486710943087"', config)
        self.assertIn('emoji_coin: str = os.getenv("EMOJI_COIN", '
                      '"5825623013852192219")', config)
        seg = HANDLERS.split("def _menu_keyboard")[1]
        seg = seg.split("def _setup_keyboard")[0]
        self.assertIn('_btn("🪙 شیر یا خط", "game:coin", '
                      'style="success", emoji="coin_flip")', seg)

    def test_all_games_edits_same_panel_into_menu(self):
        seg = HANDLERS.split('if data == "menu:all":')[1]
        seg = seg.split('if data == "rules:show":')[0]
        self.assertIn("query.edit_message_text", seg)
        self.assertIn("services.MENU_TEXT", seg)
        self.assertIn("_menu_keyboard()", seg)
        self.assertNotIn("send_message", seg)

    def test_entry_title_cards_cat_swapped(self):
        # Saeed 2026-12-18 msgs 2186/2197: 🃏 beside «کازینو»,
        # premium 🤘 beside «میویی» («بغل میویی گفتم استیکر
        # 🤘 باشه») — no cat in the title; the rules 🤘 keeps
        # rule_bullet1.
        config = (ROOT / "app" / "config.py").read_text()
        self.assertIn('"5875308385238262342"', config)  # 🃏
        self.assertIn('"6037594033755268168"', config)  # entry 🤘
        self.assertIn('"6037086549009506161"', config)  # rules 🤘
        services_src = (ROOT / "app" / "services.py").read_text()
        seg = services_src.split("ENTRY_TEXT = (")[1]
        seg = seg.split("MENU_TEXT")[0]
        self.assertIn('"🃏 کازینو میویی 🤘\\n"', seg)
        self.assertNotIn("🐱", seg)

    def test_entry_joker_replaces_title_game(self):
        # Saeed 2026-12-18 msg 2174 premium 🃏 5875308385238262342,
        # beside «کازینو» (msg 2186), premium 🤘 beside «میویی»
        # (msg 2197); the 🎮 all-games line below is unchanged.
        config = (ROOT / "app" / "config.py").read_text()
        self.assertIn('"5875308385238262342"', config)
        services_src = (ROOT / "app" / "services.py").read_text()
        seg = services_src.split("ENTRY_TEXT = (")[1]
        seg = seg.split("MENU_TEXT")[0]
        self.assertIn('"🃏 کازینو میویی 🤘\\n"', seg)
        # Msg 2222: six-game square removed, back to 🎮 line.
        # Msg 2228: exact text he sent — ┌ game list / └
        # bank-profile-rules lines under the 🎮 line.
        self.assertIn('"🎮 همه بازی‌های کازینو\\n"', seg)
        self.assertIn(
            '"┌ گردونه شانس، تاس، بولینگ، بسکتبال، دارت، پنالتی و '
            'شیر یا خط\\n"', seg)
        self.assertIn(
            '"└ بانک، پروفایل و قوانین هم توی همین پنله"', seg)

    @unittest.skipUnless(HAS_DEPS, "deps not installed")
    def test_entry_title_entities(self):
        from app import premium, services
        ents = premium.premium_entities(services.ENTRY_TEXT)
        ids = [e.custom_emoji_id for e in ents]
        self.assertIn("6037594033755268168", ids)  # 🤘 beside میویی
        self.assertIn("5875308385238262342", ids)  # 🃏 beside کازینو
        self.assertNotIn("5818862056723455339", ids)  # no cat
        self.assertNotIn("6037086549009506161", ids)  # rules 🤘
        rules_ids = [e.custom_emoji_id
                     for e in premium.premium_entities("🤘 تست")]
        self.assertEqual(rules_ids, ["6037086549009506161"])

    @unittest.skipUnless(HAS_DEPS, "deps not installed")
    def test_entry_square_entities(self):
        # Msg 2222: six game stickers removed, 🎮 line back.
        from app import premium, services
        ids = [e.custom_emoji_id for e in
               premium.premium_entities(services.ENTRY_TEXT)]
        for sticker in ("5929469353064931405",
                        "5832335747088130009",
                        "5929547568714359397",
                        "5875483791702630534",
                        "5875360259853263196",
                        "6012360486710943087"):
            self.assertNotIn(sticker, ids)
        self.assertIn("5361741454685256344", ids)  # 🎮 back

    @unittest.skipUnless(HAS_DEPS, "deps not installed")
    def test_entry_text(self):
        from app import services
        txt = services.ENTRY_TEXT
        self.assertIn("کازینو میویی", txt)
        self.assertIn("لطفاً قمار مورد نظر را انتخاب کنید", txt)
        self.assertIn("🎮 همه بازی‌های کازینو", txt)
        # Msg 2228 exact text.
        self.assertEqual(txt, (
            "🃏 کازینو میویی 🤘\n"
            "\n"
            "❗ لطفاً قمار مورد نظر را انتخاب کنید 👇\n"
            "\n"
            "🎮 همه بازی‌های کازینو\n"
            "┌ گردونه شانس، تاس، بولینگ، بسکتبال، دارت، پنالتی و "
            "شیر یا خط\n"
            "└ بانک، پروفایل و قوانین هم توی همین پنله"))
        self.assertNotIn("چرخ شانس", txt)
        for game in ("گردونه شانس", "تاس", "بولینگ", "بسکتبال",
                     "دارت", "پنالتی", "شیر یا خط"):
            self.assertIn(game, txt)


if __name__ == "__main__":
    unittest.main()
