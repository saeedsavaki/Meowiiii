"""Reply-to-deposit-guide silence (Saeed, 2026-12-18).

«وقتی ریپلای میزنم رو پنل راهنما واریز چیزی نیاد، مثلاً یه ریپلای
الکی میزنم» — any reply to the casino bot's own deposit-guide panel
must be ignored completely: no error text, no manual-approval
request, no command routing, no dice guidance/count.
"""
import ast
import pathlib
import types
import unittest

HANDLERS_PATH = (pathlib.Path(__file__).resolve().parent.parent
                 / "app" / "handlers.py")
HANDLERS = HANDLERS_PATH.read_text()

GUIDE = ("🪙 خزانه | شارژ میو پوینت\n"
         "💳 شماره حساب واسطه: 123456789012\n"
         "💰 حداقل واریز 5,000,000 میو پوینته")


def _load_helper():
    tree = ast.parse(HANDLERS)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) \
                and node.name == "_is_deposit_guide_reply":
            ns = {}
            exec(compile(ast.Module(body=[node], type_ignores=[]),
                         str(HANDLERS_PATH), "exec"), ns)
            return ns["_is_deposit_guide_reply"]
    raise AssertionError("helper missing")


def _msg(reply_text=None, reply_is_bot=True, has_reply=True):
    if not has_reply:
        return types.SimpleNamespace(reply_to_message=None)
    rep = types.SimpleNamespace(
        from_user=types.SimpleNamespace(is_bot=reply_is_bot),
        text=reply_text, caption=None)
    return types.SimpleNamespace(reply_to_message=rep)


class DepositGuideReplySilence(unittest.TestCase):
    def test_helper_matches_guide_only(self):
        fn = _load_helper()
        self.assertTrue(fn(_msg(GUIDE)))
        # a Meowie receipt / transactions panel is NOT the guide
        self.assertFalse(fn(_msg(
            "تراکنش موفقیت آمیز بود\nمبلغ: 5,000,000")))
        self.assertFalse(fn(_msg("🏦 بانک کازینو\nموجودی حسابت: 0")))
        # guide text from a human (copied) does not silence routing
        self.assertFalse(fn(_msg(GUIDE, reply_is_bot=False)))
        self.assertFalse(fn(_msg(has_reply=False)))
        # change-account guide: also silent, never the withdraw
        # amount error (Saeed, 2026-12-18 follow-up)
        self.assertTrue(fn(_msg(
            "🏦 راهنمای تغییر حساب بانک میویی 🐱\n"
            "1️⃣ داخل همین گروه بنویس: بانک میویی")))
        # the withdraw panel itself is NOT silenced — its amount
        # error belongs there and only there
        self.assertFalse(fn(_msg(
            "🐱 برداشت میوپوینت 🪙\n"
            "❗ مبلغ برداشت رو در جواب همین پنل بفرست.")))
        self.assertFalse(fn(_msg(
            "❌ مبلغ برداشت رو درست بفرست، برای مثال: 1b، 10m، 10م، 5000000")))

    def test_text_and_dice_paths_guard_first(self):
        # on_text: silence guard runs before every other route
        on_text = HANDLERS.split("async def on_text(", 1)[1]
        self.assertLess(on_text.index("_is_deposit_guide_reply(msg)"),
                        on_text.index("register_account_cmd"))
        self.assertLess(on_text.index("_is_deposit_guide_reply(msg)"),
                        on_text.index("_claim_receipt_reply"))
        # dice: guard runs before ban/maintenance/table handling
        dice = HANDLERS.split("async def on_slot_dice(", 1)[1]
        self.assertLess(dice.index("_is_deposit_guide_reply(msg)"),
                        dice.index("_player_allowed"))



class WithdrawStateClearedOnNavigation(unittest.TestCase):
    def test_bank_callbacks_clear_withdraw_prompt(self):
        # All bank screens edit the same panel message; leaving
        # withdraw for deposit / change-account / bank / menu must
        # clear the withdraw prompt so replies there are not
        # treated as a withdraw amount.
        for branch in ('data == "bank:deposit"',
                       'data == "bank:change_account"',
                       'data in ("bank:open", "bank:guide_back")',
                       'data == "bank:back"'):
            seg = HANDLERS.split(branch, 1)[1][:600]
            self.assertIn('delete(\n            f"bank_withdraw:', seg,
                          branch)

    def test_withdraw_reply_rejects_guide_panels(self):
        seg = HANDLERS.split("async def _bank_withdraw_reply", 1)[1]
        self.assertLess(seg.index("_is_deposit_guide_reply(msg)"),
                        seg.index("مبلغ برداشت رو درست بفرست"))


if __name__ == "__main__":
    unittest.main()
