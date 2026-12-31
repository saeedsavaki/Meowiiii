"""Saeed 2026-12-31: several players depositing at once must not
mix transactions. Concurrent forwards of «تراکنش های اخیر» panels
(same and different amounts, reverse arrival, edited panel, and
the same transfer forwarded twice at once) credit each source
owner exactly their own amount, duplicates only once.

The fake claim store mirrors db.claim_deposit semantics: an
advisory-style lock per tx identity, count-vs-limit dedupe, then
balance update — with shuffled delays so tasks really interleave.
"""
import asyncio
import types
import unittest

GROUP = -1005798860911
BANK_BOT = types.SimpleNamespace(
    id=999, is_bot=True, username="MeowieQIVBot")


def _panel(source, amount, balance, when="03:30"):
    return f"""💳 شماره حساب : {source}
👤 به نام : بازیکن
🪙 موجودی حساب : {balance:,}
🧾 تراکنش های اخیر
📤 کارت به کارت میویی
┘─ 💳 شماره حساب مقصد : 445566778899
┘─ 👤 به نام : Mmd mehdi
┘─ 💰 مبلغ انتقال یافته : {amount:,} 🪙
┘─ 📅 تاریخ : 11 دی 1405 , {when}
✅ موفق"""


class _Store:
    """claim_deposit semantics with per-identity locking."""

    def __init__(self, balances):
        self.balances = dict(balances)
        self.claimed = {}          # tx_key -> count
        self.locks = {}
        self.credits = []          # (uid, amount)

    async def claim(self, uid, chat, mid, amount, tx_key=None,
                    tx_limit=1, tx_keys=None):
        keys = list(tx_keys or [])
        # shuffled delay: later starters may reach the lock first
        await asyncio.sleep((uid % 5) * 0.002)
        locks = [self.locks.setdefault(k, asyncio.Lock())
                 for k, _ in sorted(keys)]
        for lock in locks:
            await lock.acquire()
        try:
            await asyncio.sleep(0.001)
            for key, limit in keys:
                if self.claimed.get(key, 0) >= max(1, limit):
                    return None
            for key, _ in keys:
                self.claimed[key] = self.claimed.get(key, 0) + 1
            self.balances[uid] += amount
            self.credits.append((uid, amount))
            return self.balances[uid]
        finally:
            for lock in reversed(locks):
                lock.release()


class ConcurrentPanelForward(unittest.IsolatedAsyncioTestCase):
    # uid -> (source account, amount, balance-after)
    PLAYERS = {
        111: ("111122223333", 5_000_000, 418_037),
        222: ("222233334444", 5_000_000, 900_000),   # same amount
        333: ("333344445555", 7_000_000, 123_456),
        444: ("444455556666", 5_000_000, 418_037),   # same amt+bal
    }

    def setUp(self):
        self.replies = {}
        self.store = _Store({uid: 0 for uid in self.PLAYERS})

    def _msg(self, uid, mid, panel=None, edited=False):
        source, amount, balance = self.PLAYERS[uid]
        replies = self.replies.setdefault(mid, [])

        async def reply_text(text, entities=None):
            replies.append(text)

        return types.SimpleNamespace(
            text=panel or _panel(source, amount, balance),
            chat_id=GROUP, message_id=mid,
            from_user=types.SimpleNamespace(id=uid, is_bot=False),
            forward_origin=types.SimpleNamespace(sender_user=BANK_BOT),
            forward_from=None, reply_to_message=None,
            reply_text=reply_text)

    async def _run(self, coros):
        import app.handlers as h

        async def ensure(update):
            uid = update.effective_message.from_user.id
            return {"telegram_id": uid,
                    "bank_account": self.PLAYERS[uid][0]}

        async def not_banned(uid):
            return False

        orig = (h._ensure_user, h.db.claim_deposit, h.db.is_banned)
        h._ensure_user = ensure
        h.db.claim_deposit = self.store.claim
        h.db.is_banned = not_banned
        try:
            return await asyncio.gather(*coros)
        finally:
            h._ensure_user, h.db.claim_deposit, h.db.is_banned = orig

    def _forward(self, uid, mid):
        import app.handlers as h
        return h._forwarded_panel_claim(
            types.SimpleNamespace(effective_message=self._msg(uid, mid)),
            types.SimpleNamespace(bot=types.SimpleNamespace(id=555)))

    async def test_concurrent_players_same_and_different_amounts(self):
        # reverse arrival order, all at once
        await self._run([self._forward(uid, 100 + uid)
                         for uid in reversed(list(self.PLAYERS))])
        for uid, (_, amount, _) in self.PLAYERS.items():
            self.assertEqual(self.store.balances[uid], amount, uid)
        self.assertEqual(sorted(self.store.credits),
                         sorted((uid, amt) for uid, (_, amt, _)
                                in self.PLAYERS.items()))

    async def test_same_transfer_forwarded_twice_concurrently(self):
        await self._run([self._forward(111, 201),
                         self._forward(111, 202),
                         self._forward(222, 203)])
        self.assertEqual(self.store.balances[111], 5_000_000)
        self.assertEqual(self.store.balances[222], 5_000_000)
        texts = [t for rs in self.replies.values() for t in rs]
        self.assertEqual(
            texts.count("⚠️ این تراکنش قبلاً ثبت و شارژ شده."), 1)

    async def test_edited_panel_concurrent_credits_nobody(self):
        import app.handlers as h
        source, amount, balance = self.PLAYERS[333]
        msg = self._msg(333, 301,
                        panel=_panel(source, amount, balance))
        msg.from_user = BANK_BOT  # edited in place by Meowie
        update = types.SimpleNamespace(effective_message=msg,
                                       edited_message=msg)
        ctx = types.SimpleNamespace(bot=types.SimpleNamespace(id=555))
        orig = h.db.claim_deposit
        h.db.claim_deposit = self.store.claim
        try:
            await asyncio.gather(
                h._auto_charge_receipt(update, ctx),
                self._run([self._forward(111, 302)]))
        finally:
            h.db.claim_deposit = orig
        self.assertEqual(self.store.balances[333], 0)
        self.assertEqual(self.store.balances[111], 5_000_000)

    def test_tx_identities_never_collide_across_players(self):
        import app.handlers as h
        seen = {}
        for uid, (source, amount, balance) in self.PLAYERS.items():
            keys = h._deposit_tx_identities(
                _panel(source, amount, balance), amount, uid, source)
            self.assertTrue(keys)
            for key, _ in keys:
                self.assertNotIn(key, seen)
                seen[key] = uid


if __name__ == "__main__":
    unittest.main()
