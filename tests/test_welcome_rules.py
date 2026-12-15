"""Welcome text + rules refresh (Saeed, 2026-12-15): admin panel
sets the new-member welcome text (bot_settings welcome_text,
{name} placeholder, empty = off); rules panel covers group locks,
fake-charge ban (locks/mute/ban removed 2026-12-15)."""
import pathlib
import unittest

APP = pathlib.Path(__file__).resolve().parent.parent / "app"
HANDLERS = (APP / "handlers.py").read_text()
MAIN = (APP / "main.py").read_text()
SERVICES = (APP / "services.py").read_text()


class Welcome(unittest.TestCase):
    def test_admin_panel_button_and_callbacks(self):
        self.assertIn('"👋 متن خوش‌آمد", "admin:welcome"', HANDLERS)
        self.assertIn('data == "admin:welcome:set"', HANDLERS)
        self.assertIn('data == "admin:welcome:off"', HANDLERS)
        self.assertIn("admin_set_welcome:", HANDLERS)
        self.assertIn("_admin_welcome_reply(update, context)", HANDLERS)

    def test_default_welcome_asks_start_in_pv_before_good_luck(self):
        # Saeed 2026-12-15: before «موفق باشی» tell newcomers to
        # start the bot in its PV before gambling.
        self.assertIn("قبل از قمار و استفاده از بات، حتماً توی پیوی بات رو استارت کنید", HANDLERS)
        self.assertLess(HANDLERS.index("قبل از قمار و استفاده از بات"),
                        HANDLERS.index("موفق باشی"))

    def test_new_member_handler(self):
        self.assertIn("async def on_new_members", HANDLERS)
        self.assertIn("filters.StatusUpdate.NEW_CHAT_MEMBERS", MAIN)
        self.assertIn("handlers.on_new_members", MAIN)
        self.assertIn('db.get_setting("welcome_text")', HANDLERS)
        self.assertIn('replace("{name}"', HANDLERS)

    def test_chat_member_join_path(self):
        # Join via link may skip the service message (2026-12-15):
        # chat_member updates must also welcome, deduped so the
        # two signals never double-welcome.
        self.assertIn("async def on_chat_member", HANDLERS)
        self.assertIn("ChatMemberHandler", MAIN)
        self.assertIn("handlers.on_chat_member", MAIN)
        self.assertIn("welcomed:{chat_id}:{member.id}", HANDLERS)


class RulesRefresh(unittest.TestCase):
    def test_group_rules_section(self):
        self.assertIn("🔒 قوانین گروه", SERVICES)
        self.assertIn("شارژ جعلی = بن", SERVICES)
        self.assertNotIn("قفل‌های گروه", SERVICES)
        self.assertIn("کمتر از مبلغ واریز نکنید", SERVICES)


if __name__ == "__main__":
    unittest.main()
