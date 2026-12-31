"""Third/final adversarial pass (Saeed 2026-12-18:
«برای یک بار و برای همیشه هر چی سوراخ هست و نیست ببند»).

Holes closed here:
- receipt with no source account + no reply chain credited the
  first claimer; name/@username payer matches (rename spoof);
  owner typed-amount auto-credit without readable proof;
- unlimited private-table password guesses (password entry
  itself returned to the group 2026-12-18 at Saeed's order,
  msg 2351: «رمز میز خصوصی هم تو پیوی بات نه، توی گروه بشه»);
- admins approving/rejecting withdrawals (add/remove admin was
  reverted the same day at Saeed's correction: «اضافه کردن ادمین
  بمونه» — admins can add/remove admins again);
- registering another player's account (chain-less panel reply,
  hand-typed number);
- banned users depositing / joining private tables via the
  pre-gate paths;
- db-level mint guards: negative deduct/credit/claim/withdraw,
  self-transfer overwrite mint.
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
HANDLERS = (ROOT / "app/handlers.py").read_text()
DB = (ROOT / "app/db.py").read_text()


def seg(start, end, text=HANDLERS):
    return text.split(start, 1)[1].split(end, 1)[0]


class DepositProofFailClosed(unittest.TestCase):
    def test_strong_proof_gate_everywhere(self):
        self.assertIn("def _deposit_proof_strong(", HANDLERS)
        # Forward-only charging (Saeed 2026-12-31): the only
        # automatic claim_deposit is the forwarded panel; the
        # other is owner manual approval recording the claim.
        self.assertEqual(HANDLERS.count("await db.claim_deposit("), 2)
        s = seg("async def _forwarded_panel_claim",
                "async def _adjust_balance_cmd")
        self.assertIn("await db.claim_deposit(", s)
        for fn, nxt in (("async def _auto_charge_receipt",
                         "async def _claim_receipt_reply"),
                        ("async def _claim_receipt_reply",
                         "async def register_tx_cmd"),
                        ("async def register_tx_cmd",
                         "def _account_from_panel")):
            self.assertNotIn("claim_deposit", seg(fn, nxt), fn)

    def test_name_username_not_proof(self):
        s = seg("def _receipt_payer_matches", "def _deposit_proof_strong")
        self.assertNotIn('payer.get("name")', s)
        self.assertNotIn('payer.get("username")', s)
        self.assertIn('payer.get("account")', s)
        # No payer identity -> False, never first-claimer.
        self.assertIn("return False", s)

    def test_find_user_by_payer_strong_only(self):
        s = seg("async def find_user_by_payer", "async def claim_deposit", DB)
        self.assertNotIn('payer.get("name")', s)
        self.assertNotIn('payer.get("username")', s)
        self.assertIn("bank_account = $1", s)

    def test_ambiguous_goes_manual_not_credit(self):
        s = seg("async def register_tx_cmd", "def _account_from_panel")
        self.assertIn("_manual_deposit_request(", s)
        # Owner typed amount no longer auto-credits.
        self.assertNotIn("owner-manual:", HANDLERS)
        self.assertNotIn("Owner's own deposit: no point", HANDLERS)

    def test_intent_requires_source_match(self):
        s = seg("async def register_tx_cmd", "def _account_from_panel")
        self.assertIn('if not _src or str(user.get("bank_account")', s)

    def test_manual_approval_owner_only(self):
        s = seg('data.startswith("admin:dep:")', 'data in ("admin:refresh"')
        self.assertIn("if not _is_owner(user_id):", s)


class PrivatePasswordInGroup(unittest.TestCase):
    """Saeed 2026-12-18 msg 2351: password entry back in the
    group, not bot PV. Attempt cap + ban checks stay."""

    def test_group_state_keys_no_pv(self):
        self.assertIn("private_setup:{user_id}", HANDLERS)
        self.assertIn("table_join_pw:{user_id}", HANDLERS)
        self.assertNotIn("private_setup_pv", HANDLERS)
        self.assertNotIn("table_join_pw_pv", HANDLERS)
        self.assertNotIn("توی پیوی بات بفرست", HANDLERS)

    def test_setup_and_join_are_group_panel_replies(self):
        for fn, nxt in (("async def _private_setup_reply",
                         "async def _private_password_reply"),
                        ("async def _private_password_reply", "_LINK_RE")):
            s = seg(fn, nxt)
            self.assertIn("_is_private_chat(update)", s, fn)
            self.assertIn("panel_message_id", s, fn)
            self.assertIn("reply_to_message", s, fn)

    def test_group_typed_command_creates(self):
        s = seg("async def _private_group_typed",
                "async def _private_table_cmd")
        self.assertIn("_private_setup_reply", s)
        self.assertNotIn("msg.delete()", s)
        self.assertNotIn("پیوی", s)

    def test_password_attempts_capped(self):
        s = seg("async def _private_password_reply", "_LINK_RE")
        self.assertIn("attempts >= 5", s)
        self.assertIn("table_pw_tries:", s)

    def test_join_prompt_points_to_group_panel(self):
        s = seg("async def _on_join", "async def _flip_coin")
        self.assertIn("در جواب پنل میز بفرست", s)
        self.assertNotIn("توی پیوی", s)

    def test_panel_guide_in_group(self):
        s = seg('data == "private:open"', '# --- bank ---')
        self.assertIn("همین‌جا توی گروه، در جواب همین پنل بفرست", s)
        self.assertNotIn("پیوی", s)


class AdminOwnerOnly(unittest.TestCase):
    def test_withdrawal_review_owner_only(self):
        s = seg('data.startswith("admin:wd:")', 'data == "admin:top"')
        self.assertIn("if not _is_owner(user_id):", s)
        self.assertLess(s.index("_is_owner"),
                        s.index("db.review_withdrawal"))
        kb = seg("def _withdrawals_keyboard", "async def _show_withdrawals")
        self.assertIn("if is_owner and not r.get", kb)

    def test_add_remove_admin_open_to_admins(self):
        # Saeed 2026-12-18: «اضافه کردن ادمین بمونه» — no owner
        # guard on add/remove admin (panel itself is admin-gated).
        s = seg("async def _admin_add_reply", "async def _admin_reply_state")
        self.assertNotIn("_is_owner", s)
        self.assertIn("db.add_admin", s)
        for marker, nxt in (('data == "admin:add"', 'data == "admin:withdrawals"'),
                            ('data.startswith("admin:rm:")', "await query.answer()")):
            s = seg(marker, nxt)
            self.assertNotIn("if not _is_owner(user_id):", s, marker)
        kb = seg("async def _admin_list_keyboard",
                 "def _withdrawals_keyboard")
        self.assertNotIn("if is_owner:", kb)
        self.assertIn('"admin:add"', kb)
        self.assertIn("admin:rm:", kb)


class RegistrationAndBans(unittest.TestCase):
    def test_register_requires_reply_chain_to_self(self):
        s = seg("async def register_account_cmd", "_TRANSFER_RE")
        self.assertIn("int(_src.id) == int(user[\"telegram_id\"])", s)

    def test_typed_account_never_registers(self):
        s = seg("async def _bank_change_account_reply", "async def bank_cmd")
        self.assertNotIn("db.set_bank_account", s)
        self.assertIn("CHANGE_ACCOUNT_GUIDE_TEXT", s)

    def test_banned_cannot_deposit_or_private(self):
        for fn, nxt in (("async def _forwarded_panel_claim",
                         "async def _adjust_balance_cmd"),
                        ("async def _private_setup_reply",
                         "async def _private_password_reply"),
                        ("async def _private_password_reply", "_LINK_RE")):
            self.assertIn("db.is_banned", seg(fn, nxt), fn)


class DbMintGuards(unittest.TestCase):
    def test_positive_amount_guards(self):
        self.assertIn('raise ValueError("credit amount must be positive")', DB)
        # claim_deposit, deduct, withdraw_deduct
        self.assertGreaterEqual(DB.count("if amount <= 0:"), 3)

    def test_self_transfer_refused(self):
        s = seg("async def transfer(", "# --- tables", DB)
        self.assertIn("sender_id == recipient_id", s)


if __name__ == "__main__":
    unittest.main()
