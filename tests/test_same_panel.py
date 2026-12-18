"""Same-panel rule audit (Saeed: nothing opens a separate panel).

Every flow that owns a panel must edit that panel in place:
admin prompts/results, bank withdraw/change-account errors and
confirmations, mini-game custom-amount errors, wheel setup
errors, private-table setup errors. Genuinely new messages stay:
first panel from a typed command, owner PV alerts, direct player
notifications, welcome, anti-spam, big-table announcement, and
deposit notices (the panel there is Meowie's, not ours to edit).
"""
import pathlib
import unittest

HANDLERS = (pathlib.Path(__file__).resolve().parent.parent
            / "app" / "handlers.py").read_text()


def seg(start, end):
    return HANDLERS.split(start, 1)[1].split(end, 1)[0]


class SamePanel(unittest.TestCase):
    def test_helper_edits_with_fallback(self):
        s = seg("async def _edit_reply_panel", "def _back_keyboard")
        self.assertIn("context.bot.edit_message_text(", s)
        self.assertIn("message_id=int(panel_message_id)", s)

    def test_admin_prompts_edit_panel(self):
        s = seg("async def _on_admin_callback", "# --- لیدربرد")
        # No prompt is sent as a new message any more.
        self.assertNotIn("msg = await context.bot.send_message", s)
        self.assertNotIn("msg.message_id", s)
        for key in ("admin_set_welcome", "admin_add", "admin_set_fee",
                    "admin_lookup", "admin_bcast", "admin_ban",
                    "admin_ticket"):
            self.assertIn(key, s)
        self.assertIn('"panel_message_id": query.message.message_id', s)

    def test_admin_replies_edit_panel(self):
        for start, end in [
                ("async def _admin_add_reply", "async def _admin_reply_state"),
                ("async def _admin_lookup_reply", "async def _admin_bcast_reply"),
                ("async def _admin_bcast_reply", "async def _admin_ban_reply"),
                ("async def _admin_ban_reply", "async def _admin_ticket_reply"),
                ("async def _admin_ticket_reply", "async def _admin_list_keyboard"),
                ("async def _admin_fee_reply", "DEFAULT_WELCOME_TEXT"),
                ("async def _admin_welcome_reply", "async def _send_welcome")]:
            s = seg(start, end)
            self.assertIn("_edit_reply_panel(", s, start)
            self.assertNotIn("msg.reply_text(", s, start)

    def test_bank_reply_flows_edit_panel(self):
        s = seg("async def _bank_withdraw_reply",
                "async def _bank_change_account_reply")
        self.assertIn("_edit_reply_panel(update, context, panel_id", s)
        # Only the deleted-panel fallback reply remains.
        self.assertEqual(s.count("msg.reply_text("), 1)
        s = seg("async def _bank_change_account_reply", "async def bank_cmd")
        self.assertIn("_edit_reply_panel(", s)
        self.assertNotIn("msg.reply_text(", s)

    def test_mini_and_setup_errors_edit_panel(self):
        s = seg("async def _mini_amount_reply", "async def mini_game_cmd")
        self.assertIn("_edit_reply_panel(", s)
        self.assertNotIn("msg.reply_text(", s)
        s = seg("async def _maybe_create_table", "async def panel_reply")
        self.assertIn("_edit_reply_panel(", s)
        self.assertNotIn("context.bot.send_message", s)
        s = seg("async def panel_reply", "async def qamar_cmd")
        self.assertIn("_edit_reply_panel(", s)
        self.assertNotIn("msg.reply_text(", s)

    def test_private_flows_no_extra_messages(self):
        # Typed private table: table panel only, no extra note.
        self.assertNotIn("میز خصوصی ساخته شد؛ فقط کسی", HANDLERS)
        # Password entry is in bot PV now (final audit); the PV
        # prompt panel edits in place via _pv_reply, and the table
        # edits its group panel via _send_table.
        s = seg("async def _private_setup_reply",
                "async def _private_password_reply")
        self.assertIn("_pv_reply(", s)
        self.assertIn("_send_table(update, context, table)", s)
        self.assertNotIn("msg.reply_text(", s)
        # Correct password: table panel refresh only.
        s = seg("async def _private_password_reply", "_LINK_RE")
        self.assertNotIn("رمز درسته، به میز خصوصی پیوستی", s)
        self.assertIn("_refresh_table(context, table)", s)

    def test_bank_copy_legacy_no_separate_number(self):
        s = seg('if data == "bank:copy":', 'if data == "bank:deposit":')
        self.assertIn("show_alert=True", s)
        self.assertNotIn("send_message", s)

    def test_join_insufficient_is_pv_notification(self):
        s = seg("async def _on_join", "async def _flip_coin")
        self.assertIn("chat_id=user_id", s)
        self.assertNotIn('chat_id=table["chat_id"], text=text', s)


if __name__ == "__main__":
    unittest.main()
