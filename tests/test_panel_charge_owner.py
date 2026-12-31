"""Saeed 2026-12-31: a player wrote «تراکنش های اخیر», tapped the
button on another player's Meowie panel, and the deposit credited
that other player. Meowie edits its panel in place, so the reply
chain still points at the panel's first owner while the panel
header/source account is the tapper's. A transactions panel must
prove ONLY its source account's registered owner."""
import types
import unittest

from app.handlers import _deposit_proof_strong, _panel_owner_mismatch

ACC = "445566778899"
PANEL = """💳 شماره حساب : 111122223333
🧾 تراکنش های اخیر
📤 کارت به کارت میویی
┘─ 💳 شماره حساب مقصد : 445566778899
┘─ 👤 به نام : Mmd mehdi
┘─ 💰 مبلغ انتقال یافته : 100,000,000 🪙
┘─ 📅 تاریخ : 24 آذر 1405 , 01:10
✅ موفق"""


def _msg(reply_to_id):
    src = types.SimpleNamespace(id=reply_to_id, is_bot=False)
    return types.SimpleNamespace(
        reply_to_message=types.SimpleNamespace(from_user=src))


class PanelChargeOwner(unittest.TestCase):
    def test_other_player_panel_never_credits_panel_owner(self):
        # Panel source = tapper (111122223333); reply chain points
        # at the panel's first owner (id 222, other account).
        first_owner = {"telegram_id": 222,
                       "bank_account": "999988887777"}
        self.assertFalse(
            _deposit_proof_strong(PANEL, _msg(222), first_owner))

    def test_source_owner_credits(self):
        tapper = {"telegram_id": 111, "bank_account": "111122223333"}
        self.assertTrue(_deposit_proof_strong(PANEL, _msg(111), tapper))

    def test_unregistered_claimer_no_credit(self):
        claimer = {"telegram_id": 333, "bank_account": None}
        self.assertFalse(
            _deposit_proof_strong(PANEL, _msg(333), claimer))

    def test_owner_mismatch_guard(self):
        self.assertTrue(_panel_owner_mismatch(_msg(222), 111))
        self.assertFalse(_panel_owner_mismatch(_msg(111), 111))


if __name__ == "__main__":
    unittest.main()


SAEED_PANEL = """💳 شماره حساب : 334455667788
👤 به نام : سعید ساواکی
🧾 تراکنش های اخیر
📤 کارت به کارت میویی
┘─ 💳 شماره حساب مقصد : 445566778899
┘─ 👤 به نام : Mmd mehdi
┘─ 💰 مبلغ انتقال یافته : 5,000,000 🪙
┘─ 📅 تاریخ : 11 دی 1405 , 03:30
✅ موفق"""


class ExactScreenshotScenario(unittest.IsolatedAsyncioTestCase):
    async def test_in_group_panel_credits_nobody(self):
        # Saeed 2026-12-31: only forwarding the panel credits.
        # The in-group edited panel (reply chain = Mmd) credits
        # neither Saeed nor Mmd by itself.
        import app.handlers as h
        users = {"334455667788": {"telegram_id": 111,
                                  "bank_account": "334455667788"},
                 "100030009000": {"telegram_id": 222,
                                  "bank_account": "100030009000"}}
        credited = {}

        async def find(payer):
            return users.get(payer.get("account"))

        async def ensure(uid, username, name):
            return {"telegram_id": uid,
                    "bank_account": "100030009000"}

        async def claim(uid, chat, mid, amount, tx_key=None,
                        tx_limit=1, tx_keys=None):
            credited["uid"] = uid
            credited["amount"] = amount
            return 107_200_001

        async def not_banned(uid):
            return False

        replies = []

        async def reply_text(text, entities=None):
            replies.append(text)

        mmd = types.SimpleNamespace(id=222, is_bot=False,
                                    username="mmd", first_name="Mmd")
        msg = types.SimpleNamespace(
            text=SAEED_PANEL, chat_id=-1005798860911, message_id=99,
            from_user=types.SimpleNamespace(
                id=999, is_bot=True, username="MeowieQIVBot"),
            reply_to_message=types.SimpleNamespace(from_user=mmd),
            reply_text=reply_text)
        update = types.SimpleNamespace(effective_message=msg)
        context = types.SimpleNamespace(
            bot=types.SimpleNamespace(id=555))
        orig = (h.db.find_user_by_payer, h.db.ensure_user,
                h.db.claim_deposit, h.db.is_banned,
                h._chat_is_allowed, h._dep_intent_matches)
        h.db.find_user_by_payer = find
        h.db.ensure_user = ensure
        h.db.claim_deposit = claim
        h.db.is_banned = not_banned
        h._chat_is_allowed = lambda chat: True

        async def intent(chat, uid, amount):
            # Saeed himself typed «5m 445566778899» = trigger.
            return uid == 111 and amount == 5_000_000
        h._dep_intent_matches = intent
        try:
            ok = await h._auto_charge_receipt(update, context)
        finally:
            (h.db.find_user_by_payer, h.db.ensure_user,
             h.db.claim_deposit, h.db.is_banned,
             h._chat_is_allowed, h._dep_intent_matches) = orig
        self.assertTrue(ok)  # handled silently
        self.assertEqual(credited, {})
        self.assertEqual(replies, [])


OTHER_DEST_PANEL = SAEED_PANEL.replace("445566778899", "777788889999")


class StrictTriggerAndDestination(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.replies = []
    """Saeed 2026-12-31: charge ONLY when the player themselves
    pays to the intermediary account. Another player triggering
    «تراکنش های اخیر» credits nobody; another destination
    credits nobody, in every path."""

    async def _auto(self, panel, intent_uid, claim_result=1):
        import app.handlers as h
        users = {"334455667788": {"telegram_id": 111,
                                  "bank_account": "334455667788"}}
        credited = {}

        async def find(payer):
            return users.get(payer.get("account"))

        async def claim(uid, chat, mid, amount, tx_key=None,
                        tx_limit=1, tx_keys=None):
            credited["uid"] = uid
            return claim_result

        async def not_banned(uid):
            return False

        async def intent(chat, uid, amount):
            return uid == intent_uid and amount == 5_000_000

        async def reply_text(text, entities=None):
            self.replies.append(text)

        msg = types.SimpleNamespace(
            text=panel, chat_id=-1005798860911, message_id=99,
            from_user=types.SimpleNamespace(
                id=999, is_bot=True, username="MeowieQIVBot"),
            reply_to_message=types.SimpleNamespace(
                from_user=types.SimpleNamespace(
                    id=222, is_bot=False, username="mmd",
                    first_name="Mmd")),
            reply_text=reply_text)
        update = types.SimpleNamespace(effective_message=msg)
        context = types.SimpleNamespace(
            bot=types.SimpleNamespace(id=555))
        orig = (h.db.find_user_by_payer, h.db.claim_deposit,
                h.db.is_banned, h._chat_is_allowed,
                h._dep_intent_matches)
        h.db.find_user_by_payer = find
        h.db.claim_deposit = claim
        h.db.is_banned = not_banned
        h._chat_is_allowed = lambda chat: True
        h._dep_intent_matches = intent
        try:
            ok = await h._auto_charge_receipt(update, context)
        finally:
            (h.db.find_user_by_payer, h.db.claim_deposit,
             h.db.is_banned, h._chat_is_allowed,
             h._dep_intent_matches) = orig
        return ok, credited

    async def test_other_trigger_credits_nobody_auto(self):
        # In-group panel never credits, whoever tapped it.
        ok, credited = await self._auto(SAEED_PANEL, intent_uid=None)
        self.assertTrue(ok)
        self.assertEqual(credited, {})

    async def test_other_destination_credits_nobody_auto(self):
        ok, credited = await self._auto(OTHER_DEST_PANEL,
                                        intent_uid=111)
        self.assertTrue(ok)  # handled silently, no reply
        self.assertEqual(credited, {})
        self.assertEqual(self.replies, [])

    def test_other_destination_no_entries(self):
        from app import rules
        self.assertEqual(
            rules.deposit_transactions_entries(
                OTHER_DEST_PANEL, "445566778899"), [])
        self.assertIsNone(rules.deposit_receipt_amount(
            OTHER_DEST_PANEL, "445566778899"))

    async def _reply_claim(self, panel, actor_id, actor_account, claim_result=1):
        import app.handlers as h
        credited = {}

        async def ensure(update):
            return {"telegram_id": actor_id,
                    "bank_account": actor_account}

        async def claim(uid, chat, mid, amount, tx_key=None,
                        tx_limit=1, tx_keys=None):
            credited["uid"] = uid
            credited["amount"] = amount
            return claim_result

        async def not_banned(uid):
            return False

        async def reply_text(text, entities=None):
            self.replies.append(text)

        receipt = types.SimpleNamespace(
            text=panel, caption=None, message_id=50,
            from_user=types.SimpleNamespace(
                id=999, is_bot=True, username="MeowieQIVBot"),
            reply_to_message=types.SimpleNamespace(
                from_user=types.SimpleNamespace(id=222,
                                                is_bot=False)))
        msg = types.SimpleNamespace(
            text="ثبت تراکنش", chat_id=-1005798860911,
            message_id=51,
            from_user=types.SimpleNamespace(id=actor_id,
                                            is_bot=False),
            reply_to_message=receipt, reply_text=reply_text)
        update = types.SimpleNamespace(message=msg)
        context = types.SimpleNamespace(
            bot=types.SimpleNamespace(id=555))
        orig = (h._ensure_user, h.db.claim_deposit, h.db.is_banned,
                h._allowed_chat)
        h._ensure_user = ensure
        h.db.claim_deposit = claim
        h.db.is_banned = not_banned
        h._allowed_chat = lambda update: True
        try:
            ok = await h._claim_receipt_reply(update, context)
        finally:
            (h._ensure_user, h.db.claim_deposit, h.db.is_banned,
             h._allowed_chat) = orig
        return ok, credited

    async def test_source_owner_reply_credits_nobody(self):
        # Replying on the in-group panel never credits; only
        # forwarding it does. Falls through to normal routing.
        ok, credited = await self._reply_claim(
            SAEED_PANEL, 111, "334455667788")
        self.assertFalse(ok)
        self.assertEqual(credited, {})

    async def test_other_player_reply_credits_nobody(self):
        ok, credited = await self._reply_claim(
            SAEED_PANEL, 222, "100030009000")
        self.assertFalse(ok)
        self.assertEqual(credited, {})

    async def test_other_destination_reply_credits_nobody(self):
        ok, credited = await self._reply_claim(
            OTHER_DEST_PANEL, 111, "334455667788")
        self.assertFalse(ok)  # no credit; ثبت تراکنش stays silent
        self.assertEqual(credited, {})
        self.assertEqual(self.replies, [])

    async def _forward(self, panel, actor_id, actor_account, claim_result=1):
        import app.handlers as h
        credited = {}

        async def ensure(update):
            return {"telegram_id": actor_id,
                    "bank_account": actor_account}

        async def claim(uid, chat, mid, amount, tx_key=None,
                        tx_limit=1, tx_keys=None):
            credited["uid"] = uid
            return claim_result

        async def not_banned(uid):
            return False

        async def reply_text(text, entities=None):
            self.replies.append(text)

        sender = types.SimpleNamespace(
            id=999, is_bot=True, username="MeowieQIVBot")
        msg = types.SimpleNamespace(
            text=panel, chat_id=-1005798860911, message_id=60,
            from_user=types.SimpleNamespace(id=actor_id,
                                            is_bot=False),
            forward_origin=types.SimpleNamespace(
                sender_user=sender),
            forward_from=None, reply_text=reply_text)
        update = types.SimpleNamespace(effective_message=msg)
        context = types.SimpleNamespace(
            bot=types.SimpleNamespace(id=555))
        orig = (h._ensure_user, h.db.claim_deposit, h.db.is_banned)
        h._ensure_user = ensure
        h.db.claim_deposit = claim
        h.db.is_banned = not_banned
        try:
            ok = await h._forwarded_panel_claim(update, context)
        finally:
            (h._ensure_user, h.db.claim_deposit,
             h.db.is_banned) = orig
        return ok, credited

    async def test_source_owner_forward_credits(self):
        ok, credited = await self._forward(
            SAEED_PANEL, 111, "334455667788")
        self.assertTrue(ok)
        self.assertEqual(credited, {"uid": 111})

    async def test_other_forward_credits_nobody(self):
        ok, credited = await self._forward(
            SAEED_PANEL, 222, "100030009000")
        self.assertEqual(credited, {})

    async def test_other_destination_forward_credits_nobody(self):
        ok, credited = await self._forward(
            OTHER_DEST_PANEL, 111, "334455667788")
        self.assertTrue(ok)  # handled silently, no reply
        self.assertEqual(credited, {})
        self.assertEqual(self.replies, [])


DUP = "⚠️ این تراکنش قبلاً ثبت و شارژ شده."


class DuplicatePanelChargeMessage(StrictTriggerAndDestination):
    """Saeed 2026-12-31: only forwarding credits, so the
    duplicate message belongs to the forward path (and to
    «ثبت تراکنش» manual requests); in-group panel/reply paths
    credit nobody and stay silent."""

    async def test_duplicate_auto_silent_no_credit(self):
        ok, credited = await self._auto(SAEED_PANEL, intent_uid=111,
                                        claim_result=None)
        self.assertTrue(ok)
        self.assertEqual(credited, {})
        self.assertEqual(self.replies, [])

    async def test_duplicate_reply_no_credit(self):
        ok, credited = await self._reply_claim(
            SAEED_PANEL, 111, "334455667788", claim_result=None)
        self.assertFalse(ok)
        self.assertEqual(credited, {})
        self.assertEqual(self.replies, [])

    async def test_duplicate_forward_says_already_charged(self):
        ok, _ = await self._forward(
            SAEED_PANEL, 111, "334455667788", claim_result=None)
        self.assertTrue(ok)
        self.assertEqual(self.replies, [DUP])

    async def test_duplicate_other_trigger_stays_silent_auto(self):
        ok, credited = await self._auto(SAEED_PANEL, intent_uid=None,
                                        claim_result=None)
        self.assertTrue(ok)
        self.assertEqual(credited, {})
        self.assertEqual(self.replies, [])
