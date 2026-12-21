"""Slot throw never silent (Saeed 2026-12-20).

«بازی اسلاتش امتیازا رو ثبت نمیکنه» — slot spun, reply on the
table panel, both players, bot said nothing, other games fine.
Every dice throw must now be logged on arrival, every rejection
logged with its reason, a failed panel edit retried plain and
then announced, and a slot sticker warned instead of ignored.
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
HANDLERS = (ROOT / "app" / "handlers.py").read_text(encoding="utf-8")
MAIN = (ROOT / "app" / "main.py").read_text(encoding="utf-8")


class SlotNeverSilent(unittest.TestCase):
    def test_all_dice_reach_handler(self):
        self.assertIn("filters.Dice.ALL", MAIN)
        self.assertIn("handlers.on_slot_dice", MAIN)

    def test_throw_logged_on_arrival(self):
        dice = HANDLERS.split("async def on_slot_dice")[1].split(
            "async def on_slot_sticker")[0]
        self.assertIn("dice throw received", dice)
        for reason in ("deposit-guide reply", "chat not allowed",
                       "forwarded/inline", "not a game emoji",
                       "dice not counted"):
            self.assertIn(reason, dice)

    def test_panel_edit_failure_logged_and_retried_plain(self):
        edit = HANDLERS.split("async def _edit_panel")[1].split(
            "def _table_keyboard")[0]
        self.assertIn("panel edit failed variant=", edit)
        # stepwise degradation, plain only as the last resort
        self.assertIn("plain-last-resort", edit)
        self.assertIn("no-button-icons", edit)
        self.assertIn("premium-only", edit)

    def test_recorded_score_announced_if_panel_edit_fails(self):
        dice = HANDLERS.split("async def on_slot_dice")[1].split(
            "async def on_slot_sticker")[0]
        self.assertIn("امتیازت ثبت شد", dice)
        self.assertIn("elif not await _refresh_table(context, table):",
                      dice)

    def test_slot_sticker_warned_not_ignored(self):
        self.assertIn("filters.Sticker.ALL", MAIN)
        self.assertIn("handlers.on_slot_sticker", MAIN)
        sticker = HANDLERS.split("async def on_slot_sticker")[1].split(
            "async def _announce_result")[0]
        self.assertIn("این استیکره، پرتاب واقعی نیست", sticker)
        # only on a reply to a bot panel: group chatter untouched
        self.assertIn("rep.from_user.is_bot", sticker)


if __name__ == "__main__":
    unittest.main()
