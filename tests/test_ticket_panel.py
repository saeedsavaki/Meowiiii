"""Ticket confirmation in same panel (Saeed, 2026-12-18 ~17:08 Tehran).

«اینم تو پنل جدا نیاد تو همون پنل اصلی ثبت تیکت بیاد» — the
«تیکتت ثبت شد» confirmation must edit the ticket panel the player
replied to, not open a separate message.
"""
import pathlib
import unittest

HANDLERS = (pathlib.Path(__file__).resolve().parent.parent
            / "app" / "handlers.py").read_text()


class TicketSamePanel(unittest.TestCase):
    def test_create_ticket_edits_panel(self):
        seg = HANDLERS.split("async def _create_ticket(")[1]
        seg = seg.split("async def ticket_cmd(")[0]
        self.assertIn("panel_message_id: int | None = None", seg)
        self.assertIn("context.bot.edit_message_text(", seg)
        self.assertIn("message_id=int(panel_message_id)", seg)
        # Answer still comes in the bot PV (Saeed, 2026-12-18).
        self.assertIn("جوابش تو پیوی بات برات میاد", seg)

    def test_ticket_reply_passes_panel_id(self):
        seg = HANDLERS.split("async def _ticket_reply(")[1]
        seg = seg.split("def _charge_keyboard(")[0]
        self.assertIn(
            'panel_message_id=int(state["panel_message_id"])', seg)


if __name__ == "__main__":
    unittest.main()
