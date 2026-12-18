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


if __name__ == "__main__":
    unittest.main()
