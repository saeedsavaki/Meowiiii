"""Owner premium-emoji id echo (Saeed 2026-12-22 02:31 Tehran):
he cannot send a premium sticker in the main chat to change the
🏦 bank emoji, so in a private chat with the bot he sends the
premium emoji and the bot replies with its custom_emoji_id.
Owner + private + emoji-only only; everything else untouched."""
import asyncio
import importlib.util
import unittest
from types import SimpleNamespace

HAS_DEPS = all(importlib.util.find_spec(m)
               for m in ("telegram", "asyncpg", "redis", "dotenv"))


def _update(text, entities, *, chat_type="private", user_id=None,
            reply_to=None, edited=False):
    from app.config import settings
    replies = []

    async def reply_text(txt, **kwargs):
        replies.append((txt, kwargs))

    msg = SimpleNamespace(
        text=text, entities=entities, reply_to_message=reply_to,
        reply_text=reply_text)
    upd = SimpleNamespace(
        effective_message=msg,
        effective_chat=SimpleNamespace(type=chat_type),
        effective_user=SimpleNamespace(
            id=settings.owner_id if user_id is None else user_id),
        edited_message=msg if edited else None)
    return upd, replies


def _ent(offset, length, cid):
    return SimpleNamespace(type="custom_emoji", offset=offset,
                           length=length, custom_emoji_id=cid)


@unittest.skipUnless(HAS_DEPS, "deps not installed")
class OwnerCustomEmojiReply(unittest.TestCase):
    def run_reply(self, upd):
        from app.handlers import _owner_custom_emoji_reply
        return asyncio.run(_owner_custom_emoji_reply(upd))

    def test_owner_private_premium_emoji_echoes_id(self):
        # 🏦 is 2 UTF-16 units.
        upd, replies = _update("🏦", [_ent(0, 2, "123456789")])
        self.assertTrue(self.run_reply(upd))
        self.assertEqual(len(replies), 1)
        txt, kwargs = replies[0]
        self.assertIn("🏦 123456789", txt)
        code = [e for e in kwargs["entities"]
                if str(e.type) == "code"]
        self.assertEqual(len(code), 1)

    def test_multiple_emoji_each_listed(self):
        upd, replies = _update(
            "🏦 ➕", [_ent(0, 2, "111"), _ent(3, 1, "222")])
        self.assertTrue(self.run_reply(upd))
        txt = replies[0][0]
        self.assertIn("🏦 111", txt)
        self.assertIn("➕ 222", txt)

    def test_group_message_untouched(self):
        upd, replies = _update(
            "🏦", [_ent(0, 2, "123")], chat_type="supergroup")
        self.assertFalse(self.run_reply(upd))
        self.assertEqual(replies, [])

    def test_non_owner_untouched(self):
        upd, replies = _update("🏦", [_ent(0, 2, "123")], user_id=42)
        self.assertFalse(self.run_reply(upd))
        self.assertEqual(replies, [])

    def test_plain_owner_message_untouched(self):
        upd, replies = _update("سلام", [])
        self.assertFalse(self.run_reply(upd))
        self.assertEqual(replies, [])

    def test_command_with_premium_emoji_keeps_routing(self):
        upd, replies = _update("بانک 🏦", [_ent(5, 2, "123")])
        self.assertFalse(self.run_reply(upd))
        self.assertEqual(replies, [])

    def test_reply_and_edited_untouched(self):
        upd, replies = _update(
            "🏦", [_ent(0, 2, "123")], reply_to=SimpleNamespace())
        self.assertFalse(self.run_reply(upd))
        upd, replies = _update("🏦", [_ent(0, 2, "123")], edited=True)
        self.assertFalse(self.run_reply(upd))
        self.assertEqual(replies, [])


if __name__ == "__main__":
    unittest.main()
