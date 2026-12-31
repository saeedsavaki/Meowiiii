"""Saeed 2026-12-31: «فقط با فوروارد پنل تراکنش های اخیر شارژ
بشه» — paying the intermediary must NOT credit instantly; the
receipt and the in-group panel credit nobody. Only forwarding
the «تراکنش های اخیر» panel into Saeed's own allowed casino
group (-1005798860911) credits; forwarding it to another group
or a private chat credits nobody. «ثبت تراکنش» on the forwarded
panel only opens an owner manual-review request."""
import types
import unittest

GROUP = -1005798860911
PANEL = """💳 شماره حساب : 334455667788
👤 به نام : سعید ساواکی
🧾 تراکنش های اخیر
📤 کارت به کارت میویی
┘─ 💳 شماره حساب مقصد : 445566778899
┘─ 👤 به نام : Mmd mehdi
┘─ 💰 مبلغ انتقال یافته : 5,000,000 🪙
┘─ 📅 تاریخ : 11 دی 1405 , 03:30
✅ موفق"""
RECEIPT = """کارت به کارت میویی
شماره حساب مقصد : 445566778899
به نام : Mmd mehdi
مبلغ کارت به کارت : 5,000,000
تراکنش موفقیت آمیز بود
موجودی حسابت : 418,037"""
BANK_BOT = types.SimpleNamespace(
    id=999, is_bot=True, username="MeowieQIVBot")


def _ctx():
    return types.SimpleNamespace(bot=types.SimpleNamespace(id=555))


class ForwardOnlyCharge(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.replies = []
        self.credited = {}

    async def _reply_text(self, text, entities=None):
        self.replies.append(text)

    async def _claim(self, uid, chat, mid, amount, tx_key=None,
                     tx_limit=1, tx_keys=None):
        self.credited["uid"] = uid
        self.credited["amount"] = amount
        return 15_000_000

    async def test_receipt_in_group_no_instant_charge(self):
        import app.handlers as h
        msg = types.SimpleNamespace(
            text=RECEIPT, chat_id=GROUP, message_id=70,
            from_user=BANK_BOT, reply_to_message=None,
            reply_text=self._reply_text)
        orig = h.db.claim_deposit
        h.db.claim_deposit = self._claim
        try:
            ok = await h._auto_charge_receipt(
                types.SimpleNamespace(effective_message=msg), _ctx())
        finally:
            h.db.claim_deposit = orig
        self.assertTrue(ok)  # handled silently
        self.assertEqual(self.credited, {})
        self.assertEqual(self.replies, [])

    async def test_button_tap_edited_panel_no_instant_charge(self):
        # Tapping «تراکنش های اخیر» makes Meowie EDIT its panel
        # in place in the group. That edited panel must credit
        # nobody instantly — only forwarding it does.
        import app.handlers as h
        msg = types.SimpleNamespace(
            text=PANEL, chat_id=GROUP, message_id=71,
            from_user=BANK_BOT,
            reply_to_message=types.SimpleNamespace(
                from_user=types.SimpleNamespace(id=111,
                                                is_bot=False)),
            reply_text=self._reply_text)
        update = types.SimpleNamespace(
            effective_message=msg, edited_message=msg)
        orig = h.db.claim_deposit
        h.db.claim_deposit = self._claim
        try:
            ok = await h._auto_charge_receipt(update, _ctx())
        finally:
            h.db.claim_deposit = orig
        self.assertTrue(ok)  # handled silently
        self.assertEqual(self.credited, {})
        self.assertEqual(self.replies, [])

    async def _forward(self, chat_id):
        import app.handlers as h

        async def ensure(update):
            return {"telegram_id": 111,
                    "bank_account": "334455667788"}

        async def not_banned(uid):
            return False

        msg = types.SimpleNamespace(
            text=PANEL, chat_id=chat_id, message_id=60,
            from_user=types.SimpleNamespace(id=111, is_bot=False),
            forward_origin=types.SimpleNamespace(
                sender_user=BANK_BOT),
            forward_from=None, reply_text=self._reply_text)
        orig = (h._ensure_user, h.db.claim_deposit, h.db.is_banned)
        h._ensure_user = ensure
        h.db.claim_deposit = self._claim
        h.db.is_banned = not_banned
        try:
            return await h._forwarded_panel_claim(
                types.SimpleNamespace(effective_message=msg), _ctx())
        finally:
            h._ensure_user, h.db.claim_deposit, h.db.is_banned = orig

    async def test_forward_in_allowed_group_credits(self):
        ok = await self._forward(GROUP)
        self.assertTrue(ok)
        self.assertEqual(self.credited,
                         {"uid": 111, "amount": 5_000_000})

    async def test_forward_in_other_group_credits_nobody(self):
        ok = await self._forward(-1001234567890)
        self.assertFalse(ok)
        self.assertEqual(self.credited, {})
        self.assertEqual(self.replies, [])

    async def test_forward_in_private_credits_nobody(self):
        ok = await self._forward(111)
        self.assertFalse(ok)
        self.assertEqual(self.credited, {})
        self.assertEqual(self.replies, [])

    async def _register_tx(self, already):
        import app.handlers as h
        manual = {}

        async def ensure(update):
            return {"telegram_id": 111,
                    "bank_account": "334455667788"}

        async def manual_req(update, context, user, amount, receipt,
                             tx_keys=None):
            manual["amount"] = amount
            manual["tx_keys"] = tx_keys

        async def claimed(keys):
            return already

        panel_msg = types.SimpleNamespace(
            text=PANEL, caption=None, message_id=60,
            from_user=types.SimpleNamespace(id=111, is_bot=False),
            forward_origin=types.SimpleNamespace(
                sender_user=BANK_BOT),
            forward_from=None, reply_to_message=None)
        msg = types.SimpleNamespace(
            text="ثبت تراکنش 5m", chat_id=GROUP, message_id=61,
            from_user=types.SimpleNamespace(id=111, is_bot=False),
            reply_to_message=panel_msg, reply_text=self._reply_text)
        update = types.SimpleNamespace(
            message=msg,
            effective_user=types.SimpleNamespace(
                id=111, first_name="سعید"))
        orig = (h._ensure_user, h._manual_deposit_request,
                h.db.claim_deposit, h.db.deposit_tx_claimed)
        h._ensure_user = ensure
        h._manual_deposit_request = manual_req
        h.db.claim_deposit = self._claim
        h.db.deposit_tx_claimed = claimed
        try:
            await h.register_tx_cmd(update, _ctx())
        finally:
            (h._ensure_user, h._manual_deposit_request,
             h.db.claim_deposit, h.db.deposit_tx_claimed) = orig
        return manual

    async def test_register_tx_on_forwarded_panel_manual_only(self):
        manual = await self._register_tx(already=False)
        self.assertEqual(manual["amount"], 5_000_000)
        self.assertTrue(manual["tx_keys"])
        self.assertEqual(self.credited, {})  # no instant credit

    async def test_register_tx_already_charged_says_duplicate(self):
        manual = await self._register_tx(already=True)
        self.assertEqual(manual, {})
        self.assertEqual(self.credited, {})
        self.assertEqual(
            self.replies, ["⚠️ این تراکنش قبلاً ثبت و شارژ شده."])


if __name__ == "__main__":
    unittest.main()
