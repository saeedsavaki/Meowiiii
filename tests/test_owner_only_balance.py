"""Saeed 2026-12-31: «مالک فقط بتونه موجودی فیک اضافه کنه» —
every manual balance path (اصلاح موجودی, manual deposit approval,
withdrawal approve/reject refund) is OWNER-only. A bot admin who
is not the owner, and an ordinary player, can mint nothing."""
import json
import types
import unittest

OWNER = 5842574486
ADMIN = 222
PLAYER = 333
TARGET = 111


def _user(uid):
    return types.SimpleNamespace(id=uid, is_bot=False,
                                 username="u", first_name="U")


class OwnerOnlyBalance(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.replies = []
        self.calls = []

    async def _reply_text(self, text, entities=None):
        self.replies.append(text)

    async def _adjust(self, uid):
        import app.handlers as h

        async def ensure(tid, username, name):
            self.calls.append(("ensure", tid))

        async def adjust(tid, delta):
            self.calls.append(("adjust", tid, delta))
            return 15_000_000

        msg = types.SimpleNamespace(
            text="اصلاح موجودی +5m", reply_text=self._reply_text,
            reply_to_message=types.SimpleNamespace(
                from_user=_user(TARGET)))
        update = types.SimpleNamespace(
            effective_message=msg, effective_user=_user(uid))
        orig = (h.db.ensure_user, h.db.adjust_balance)
        h.db.ensure_user, h.db.adjust_balance = ensure, adjust
        try:
            return await h._adjust_balance_cmd(update, None)
        finally:
            h.db.ensure_user, h.db.adjust_balance = orig

    async def test_adjust_owner_can_admin_and_player_cannot(self):
        self.assertTrue(await self._adjust(OWNER))
        self.assertIn(("adjust", TARGET, 5_000_000), self.calls)
        for uid in (ADMIN, PLAYER):
            self.calls = []
            self.assertTrue(await self._adjust(uid))
            self.assertEqual(self.calls, [])

    async def _admin_callback(self, uid, data):
        import app.handlers as h
        answers = []

        async def answer(text=None, show_alert=False):
            answers.append(text)

        async def edit(text, entities=None, reply_markup=None):
            self.replies.append(text)

        async def credit(tid, amount, kind):
            self.calls.append(("credit", tid, amount))
            return 15_000_000

        async def claim(tid, chat, mid, amount, tx_keys=None):
            self.calls.append(("credit", tid, amount))
            return 15_000_000

        async def review(tx_id, admin_id, approve):
            self.calls.append(("review", tx_id, admin_id, approve))
            return {"amount": -5_000_000}

        async def withdrawals(query, user_id):
            pass

        class FakeRedis:
            async def set(self, *a, **k):
                return True

            async def get(self, *a, **k):
                return json.dumps({"chat_id": -1, "receipt_message_id": 2,
                    "target_id": TARGET, "amount": 5_000_000,
                    "tx_keys": [["bal", "x", 1]]})

        query = types.SimpleNamespace(
            answer=answer, edit_message_text=edit,
            message=types.SimpleNamespace(message_id=9))
        update = types.SimpleNamespace(
            effective_chat=types.SimpleNamespace(id=OWNER),
            effective_user=_user(uid))
        ctx = types.SimpleNamespace(bot=types.SimpleNamespace(
            send_message=self._send))
        orig = (h.db.credit, h.db.claim_deposit, h.db.review_withdrawal,
                h.rds.get_redis, h._show_withdrawals)
        h.db.credit, h.db.claim_deposit, h.db.review_withdrawal = credit, claim, review
        h.rds.get_redis = lambda: FakeRedis()
        h._show_withdrawals = withdrawals
        try:
            await h._on_admin_callback(update, ctx, query, data)
        finally:
            (h.db.credit, h.db.claim_deposit, h.db.review_withdrawal,
             h.rds.get_redis, h._show_withdrawals) = orig
        return answers

    async def _send(self, chat_id=None, text=None, entities=None):
        pass

    async def test_manual_deposit_owner_only(self):
        data = f"admin:dep:ok:{TARGET}:5000000:key1"
        await self._admin_callback(OWNER, data)
        self.assertIn(("credit", TARGET, 5_000_000), self.calls)
        for uid in (ADMIN, PLAYER):
            self.calls = []
            answers = await self._admin_callback(uid, data)
            self.assertEqual(self.calls, [])
            self.assertTrue(any("فقط مالک" in (a or "")
                                for a in answers))

    async def test_withdrawal_review_owner_only(self):
        for data in ("admin:wd:ok:7", "admin:wd:no:7"):
            self.calls = []
            await self._admin_callback(OWNER, data)
            self.assertEqual(len(self.calls), 1)
            self.assertEqual(self.calls[0][0], "review")
            for uid in (ADMIN, PLAYER):
                self.calls = []
                answers = await self._admin_callback(uid, data)
                self.assertEqual(self.calls, [])
                self.assertTrue(any("فقط مالک" in (a or "")
                                    for a in answers))
