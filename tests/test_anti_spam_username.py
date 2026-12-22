"""Plain usernames/ids and allowed Telegram links stay.

Saeed, 2026-12-22 04:05 Tehran: «وقتی ممبر ها یوزر نیم یا ایدی
میفرستن پیامشون پاک نشه درستش کن بعد قوانین کازینو رو هم درست کن»,
then 04:08-04:10: «یوزرنیم گروه خودمون مجازه که بفرستن تو گروه»,
«اگه به صورت لینک هم بود واسه گپ خودم بود تو گروه فرستادن
پاک نشه», and «این هم مجاز باشه لینکش @Savakimiopoit»,
corrected 04:11: «نه پاک بشه، https://t.me/themiopoint
این پاک نشه», then 04:13: «لینک پیام های گپم رو مثلا
ممبرا کپی میکنن میفرستن واسه کسی تو گروه اونا هم پاک
نشن», and 04:15: «لینک پیام های چنلی که بهت دادم هم
پاک نشه». The anti-spam regex used to treat every
@username as a link. Boundary now: @username / numeric id
alone is allowed, and so is a t.me/telegram.me link to
the username of the chat itself, a message in that chat,
@themiopoint, or a message there; a link to
@Savakimiopoit is deleted.
Any other actual link
(https://,
www., t.me/, telegram.me/) from a non-admin is still
deleted, and the rules say so.
"""
import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

HAS_DEPS = all(importlib.util.find_spec(m) for m in
               ("telegram", "asyncpg", "redis", "dotenv"))
# Import at module load, before other test modules install
# telegram/dotenv stubs into sys.modules (see
# test_billion_shorthand.py). Alphabetically this module
# loads before those stub modules.
if HAS_DEPS:
    from app import handlers, services
    from app.premium import premium_entities


def _update(text, chat_username="MeowieGroup"):
    msg = SimpleNamespace(
        text=text,
        from_user=SimpleNamespace(id=777, is_bot=False,
                                  first_name="ممبر"),
        delete=AsyncMock())
    chat = SimpleNamespace(
        id=handlers.settings.allowed_chat_id, type="supergroup",
        username=chat_username)
    return SimpleNamespace(message=msg, effective_chat=chat), msg


@unittest.skipUnless(HAS_DEPS, "telegram/asyncpg not installed")
class AntiSpamUsername(unittest.IsolatedAsyncioTestCase):
    async def _run(self, text, chat_username="MeowieGroup"):
        update, msg = _update(text, chat_username)
        context = SimpleNamespace(
            bot=SimpleNamespace(send_message=AsyncMock()))
        with patch.object(handlers, "_is_admin",
                          AsyncMock(return_value=False)):
            handled = await handlers._anti_spam(update, context)
        return handled, msg, context

    async def test_plain_username_and_id_stay(self):
        for text in ("@some_user", "یوزرنیمم @some_user هست",
                     "@Savakimiopoit", "@themiopoint",
                     "آیدیم 123456789", "123456789"):
            handled, msg, context = await self._run(text)
            self.assertFalse(handled, text)
            msg.delete.assert_not_awaited()
            context.bot.send_message.assert_not_awaited()

    async def test_real_links_still_deleted(self):
        for text in ("https://example.com/x", "www.example.com",
                     "t.me/somechannel", "telegram.me/somechannel",
                     "@some_user https://example.com"):
            handled, msg, context = await self._run(text)
            self.assertTrue(handled, text)
            msg.delete.assert_awaited_once()
            context.bot.send_message.assert_awaited_once()

    async def test_own_group_link_stays(self):
        for text in ("t.me/MeowieGroup",
                     "telegram.me/MeowieGroup",
                     "https://t.me/MeowieGroup",
                     "http://www.telegram.me/MeowieGroup/",
                     "www.t.me/meowiegroup?start=abc",
                     "لینک گپ خودمون: https://t.me/MeowieGroup/?x=1",
                     "@MeowieGroup t.me/MeowieGroup"):
            handled, msg, context = await self._run(text)
            self.assertFalse(handled, text)
            msg.delete.assert_not_awaited()
            context.bot.send_message.assert_not_awaited()

    async def test_own_group_message_link_stays(self):
        for text in ("t.me/MeowieGroup/123",
                     "telegram.me/MeowieGroup/123",
                     "https://t.me/MeowieGroup/123",
                     "http://www.telegram.me/MeowieGroup/123/",
                     "www.t.me/meowiegroup/123?comment=456",
                     "https://t.me/MeowieGroup/123?thread=456",
                     "https://t.me/MeowieGroup/123/?comment=456#x",
                     "این پیام رو ببین: https://t.me/MeowieGroup/123",
                     "(https://t.me/MeowieGroup/123)"):
            handled, msg, context = await self._run(text)
            self.assertFalse(handled, text)
            msg.delete.assert_not_awaited()
            context.bot.send_message.assert_not_awaited()

    async def test_themiopoint_link_stays(self):
        for text in ("t.me/themiopoint",
                     "telegram.me/themiopoint",
                     "https://t.me/themiopoint",
                     "http://www.telegram.me/themiopoint/",
                     "www.t.me/TheMioPoint?start=abc",
                     "لینک: https://t.me/THEMIOPOINT/?x=1#y",
                     "@themiopoint t.me/themiopoint",
                     "t.me/themiopoint/123",
                     "telegram.me/themiopoint/123",
                     "https://t.me/themiopoint/123",
                     "http://www.telegram.me/themiopoint/123/",
                     "www.t.me/TheMioPoint/123?comment=456",
                     "https://t.me/THEMIOPOINT/123?thread=456",
                     "https://t.me/themiopoint/123/?comment=456#x",
                     "این پیام چنل رو ببین: https://t.me/themiopoint/123",
                     "(https://t.me/themiopoint/123)"):
            handled, msg, context = await self._run(text)
            self.assertFalse(handled, text)
            msg.delete.assert_not_awaited()
            context.bot.send_message.assert_not_awaited()

    async def test_themiopoint_mixed_similar_and_savakimiopoit_deleted(self):
        for text in ("t.me/themiopoint t.me/somechannel",
                     "https://t.me/themiopoint https://example.com",
                     "t.me/themiopoint/123 t.me/somechannel/456",
                     "https://t.me/themiopoint/123 https://example.com",
                     # A non-numeric path is not a message id.
                     "t.me/themiopoint/abc",
                     "t.me/themiopoint/123abc",
                     # A different username that merely starts
                     # with the allowed one is not exempt.
                     "t.me/themiopoint2",
                     "t.me/themiopoint_extra",
                     # Saeed corrected the named exemption:
                     # this link is deleted, not allowed.
                     "t.me/Savakimiopoit",
                     "https://t.me/Savakimiopoit",
                     "@Savakimiopoit t.me/Savakimiopoit"):
            handled, msg, context = await self._run(text)
            self.assertTrue(handled, text)
            msg.delete.assert_awaited_once()
            context.bot.send_message.assert_awaited_once()

    async def test_own_group_link_mixed_with_other_link_deleted(self):
        for text in ("t.me/MeowieGroup t.me/somechannel",
                     "https://t.me/MeowieGroup https://example.com",
                     # A message link of another group/channel
                     # is still another link.
                     "t.me/somechannel/123",
                     "https://telegram.me/somechannel/123?comment=456",
                     # Our message link mixed with another
                     # link is deleted because of the other.
                     "t.me/MeowieGroup/123 t.me/somechannel/456",
                     "https://t.me/MeowieGroup/123 https://example.com",
                     # A different username that merely starts
                     # with the group's username is not ours.
                     "t.me/MeowieGroup2",
                     "t.me/MeowieGroup_extra",
                     "t.me/MeowieGroup2/123",
                     # A non-numeric path is not a message id.
                     "t.me/MeowieGroup/abc",
                     "t.me/MeowieGroup/123abc"):
            handled, msg, context = await self._run(text)
            self.assertTrue(handled, text)
            msg.delete.assert_awaited_once()
            context.bot.send_message.assert_awaited_once()

    async def test_no_chat_username_keeps_previous_behaviour(self):
        for text in ("t.me/MeowieGroup", "t.me/MeowieGroup/123"):
            handled, msg, context = await self._run(
                text, chat_username=None)
            self.assertTrue(handled, text)
            msg.delete.assert_awaited_once()
            context.bot.send_message.assert_awaited_once()

    def test_rules_match_new_boundary(self):
        self.assertIn(
            "🔢 لینک تبلیغاتی برای غیرادمین حذف می‌شه؛ "
            "یوزرنیم یا آیدی ساده، لینک گروه و پیام‌های خودمون و "
            "لینک و پیام‌های \u200fthemiopoint آزاده و کاربر "
            "بن‌شده از همه "
            "امکانات کازینو محرومه.\n",
            services.RULES_TEXT)
        self.assertNotIn("لینک و آیدی تبلیغاتی", services.RULES_TEXT)
        # No sticker added: rules stay within Telegram's cap.
        self.assertLessEqual(
            len(premium_entities(services.RULES_TEXT)), 50)


if __name__ == "__main__":
    unittest.main()
