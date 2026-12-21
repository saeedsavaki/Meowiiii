"""«1b» = ۱ میلیارد everywhere an amount is typed (Saeed,
2026-12-22: «دستور 1b، 100b کلا کار کنه مثلا برای زدن مبلغ و
چیدن میز برای برداشت میوپوینت و هر چیز دیگه»).

One parser (_parse_coin_amount) serves every typed amount; these
tests pin the billion shorthand, the cap, and that the withdraw /
table / transfer / admin-fee routes really go through it. The
help texts must also SAY 1b works (Saeed: «توضیحات قسمت برداشت
هم اضافه کن که دستور 1b هم کار میکنه»).
"""
import importlib.util
import pathlib
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

HAS_DEPS = all(importlib.util.find_spec(m) for m in
               ("telegram", "asyncpg", "redis", "dotenv"))
HANDLERS = pathlib.Path("app/handlers.py").read_text(encoding="utf-8")
# Import handlers/services NOW, at module load: other test modules
# install telegram/dotenv stubs into sys.modules at import time,
# and a later `from app import handlers` would then fail (the
# pre-existing test_money_flows discover error). Alphabetically
# this module loads before those stub modules.
if HAS_DEPS:
    from app import handlers, services  # noqa: F401
SERVICES = pathlib.Path("app/services.py").read_text(encoding="utf-8")


@unittest.skipUnless(HAS_DEPS, "telegram/asyncpg not installed")
class BillionShorthand(unittest.TestCase):
    def test_billion_forms(self):
        _parse_coin_amount = handlers._parse_coin_amount
        cases = {"1b": 1_000_000_000, "100b": 100_000_000_000,
                 "1.5b": 1_500_000_000, "1B": 1_000_000_000,
                 "۱b": 1_000_000_000, "1میلیارد": 1_000_000_000,
                 "۱میلیارد": 1_000_000_000, "1ب": 1_000_000_000,
                 "2.5ب": 2_500_000_000, "1,000b": 1_000_000_000_000,
                 # older shorthands unchanged
                 "10m": 10_000_000, "10م": 10_000_000,
                 "5000k": 5_000_000, "5000000": 5_000_000}
        for raw, want in cases.items():
            self.assertEqual(_parse_coin_amount(raw), want, raw)

    def test_rejects_and_cap(self):
        _parse_coin_amount = handlers._parse_coin_amount
        for raw in ("0b", "-1b", "b", "1bb", "1.5.2b", "abc", "",
                    "1000000001b", "2000000000b"):  # over 10**18 cap
            self.assertIsNone(_parse_coin_amount(raw), raw)
        self.assertEqual(_parse_coin_amount("1000000000b"), 10**18)

    def test_transfer_alias_is_same_parser(self):
        _parse_transfer_amount = handlers._parse_transfer_amount
        self.assertEqual(_parse_transfer_amount("1b"), 1_000_000_000)
        self.assertEqual(_parse_transfer_amount("100b"), 100_000_000_000)


class RoutesUseCoinParser(unittest.TestCase):
    """Every typed-amount route goes through _parse_coin_amount
    (transfer via its alias); IDs stay on plain _parse_amount."""

    def _segment(self, start, end):
        return HANDLERS.split(start, 1)[1].split(end, 1)[0]

    def test_withdraw_table_mini_private_deposit_adjust(self):
        for start, end in (
                ("async def _bank_withdraw_reply",
                 "async def _bank_change_account_reply"),
                ("async def panel_reply", "async def qamar_cmd"),
                ("async def qamar_cmd", "async def on_callback"),
                ("async def _mini_amount_reply", "async def mini_game_cmd"),
                ("async def _private_setup_reply",
                 "async def _private_password_reply"),
                ("async def register_tx_cmd",
                 "def _account_from_panel"),
                ("async def _adjust_balance_cmd", "async def on_text"),
                ("async def _admin_fee_reply",
                 "DEFAULT_WELCOME_TEXT")):
            self.assertIn("_parse_coin_amount", self._segment(start, end),
                          start)

    def test_transfer_route(self):
        seg = self._segment("async def transfer_cmd",
                            "def _min_entry_text")
        self.assertIn("_parse_transfer_amount(amount_raw)", seg)

    def test_ids_stay_plain(self):
        for start, end in (
                ("async def _admin_add_reply",
                 "async def _admin_reply_state"),
                ("async def _admin_lookup_reply",
                 "async def _admin_bcast_reply"),
                ("async def _admin_ban_reply",
                 "async def _admin_ticket_reply")):
            seg = self._segment(start, end)
            self.assertIn("_parse_amount(", seg, start)
            self.assertNotIn("_parse_coin_amount", seg, start)


@unittest.skipUnless(HAS_DEPS, "telegram/asyncpg not installed")
class WithdrawAccepts1b(unittest.IsolatedAsyncioTestCase):
    async def test_withdraw_reply_1b_deducts_billion(self):
        from app import db
        user = {"telegram_id": 42, "username": "p",
                "first_name": "بازیکن", "balance": 5_000_000_000,
                "bank_account": "123456789012"}
        msg = SimpleNamespace(
            text="1b", chat_id=-1001,
            reply_to_message=SimpleNamespace(
                message_id=77, text="برداشت میوپوینت", caption=None,
                from_user=SimpleNamespace(id=999, is_bot=True)),
            reply_text=AsyncMock())
        update = SimpleNamespace(
            message=msg,
            effective_user=SimpleNamespace(id=42),
            effective_chat=SimpleNamespace(id=-1001))
        context = SimpleNamespace(bot=SimpleNamespace(
            send_message=AsyncMock(), edit_message_text=AsyncMock()))
        fake_redis = SimpleNamespace(
            get=AsyncMock(return_value='{"panel_message_id": 77}'),
            getdel=AsyncMock(return_value='{"panel_message_id": 77}'),
            delete=AsyncMock(), set=AsyncMock())
        deduct = AsyncMock(return_value=(4_000_000_000, 3, 250_000))
        with patch.object(handlers, "_ensure_user",
                          AsyncMock(return_value=user)), \
             patch.object(handlers.rds, "get_redis",
                          return_value=fake_redis), \
             patch.object(db, "withdraw_deduct", deduct):
            handled = await handlers._bank_withdraw_reply(update, context)
        self.assertTrue(handled)
        deduct.assert_awaited_once_with(42, 1_000_000_000)


@unittest.skipUnless(HAS_DEPS, "telegram/asyncpg not installed")
class HelpTextsSayShorthandForms(unittest.TestCase):
    # Saeed 2026-12-22 01:47: «هیچ جای بات عدد فارسی نباشه و برای
    # میلیون و میلیارد توضیحات نزار هیچ جا» — amount examples are
    # just the forms 10م / 10m / 10b, no «یعنی میلیون/میلیارد», and
    # no Persian digits anywhere in user-visible text. Premium
    # keycap stickers (1️⃣ 2️⃣) stay as they are.
    FORMS = ("10م", "10m", "10b")

    def assert_forms(self, txt):
        for form in self.FORMS:
            self.assertIn(form, txt, form)

    def test_withdraw_panel_explains_forms(self):
        txt = services.withdraw_text("100030009000", 0, "250000")
        self.assert_forms(txt)
        # Saeed 2026-12-22 01:48: «بنویس برای مثال: اینجوری» —
        # «برای مثال:» comes before the amount examples.
        # Saeed 2026-12-22 02:02: «1b چرا الان وسطه» — RLM
        # (U+200F) before every example keeps the visual order
        # 10م، 10m، 10b in the RTL panel; stripped of RLM the
        # text is exactly the natural-order list. Saeed 02:06:
        # «فقط 1b بشه 10b» — billion example is 10b.
        self.assertIn("مبلغ رو کوتاه هم می‌تونی بنویسی، برای مثال: "
                      "\u200f10م، \u200f10m، \u200f10b.", txt)
        self.assertIn("برای مثال: 10م، 10m، 10b.",
                      txt.replace("\u200f", ""))
        self.assertNotIn("یعنی", txt.split("مبلغ رو کوتاه")[1])

    def test_amount_examples_say_for_example(self):
        self.assertEqual(
            handlers.AMOUNT_HINT,
            "مبلغ کوتاه، برای مثال: \u200f10م، \u200f10m، \u200f10b")
        self.assertEqual(
            handlers.AMOUNT_HINT.replace("\u200f", ""),
            "مبلغ کوتاه، برای مثال: 10م، 10m، 10b")
        for txt in (services.AMOUNT_PROMPT,
                    services.transfer_usage_text(),
                    services.deposit_guide_text(),
                    services.RULES_TEXT,
                    handlers._mini_game_text("dice"),
                    handlers._min_entry_text()):
            self.assertIn("برای مثال:", txt)
        # Saeed 2026-12-22 01:53: «بین 10 م و 10m و 1b یا نزار
        # ویرگول بزار» — Persian comma between amount examples,
        # never «یا».
        for src in (HANDLERS, SERVICES):
            self.assertIn("\\u200f10م، \\u200f10m، \\u200f10b", src)
            self.assertNotIn("10م، 10m، 10b", src)
            self.assertNotIn("10م یا 10m", src)
            self.assertNotIn("5000000 یا 10م", src)
        # no amount example left behind «مثلاً»/«مثال:» in user texts
        for src in (HANDLERS, SERVICES):
            self.assertNotIn("مثلاً 5000000", src)
            self.assertNotIn('"مثال: 5000000', src)
            self.assertNotIn("مبلغ کوتاه: 10م", src)

    def test_rules_say_shorthand_works_everywhere(self):
        # Saeed 2026-12-22 03:14/03:18: rules get a clear line
        # that the short amount commands م، m، b work everywhere
        # in the bot, examples 10م، 10m، 10b comma-separated with
        # no «و» between them and 10b last, not in the middle.
        # RLM before the Latin commands/examples keeps the RTL
        # visual order م، m، b and 10م، 10m، 10b.
        self.assertIn(
            "💰 مبلغ کوتاه\n"
            "🤘 دستورهای مبلغ کوتاه م، \u200fm، \u200fb همه جای بات کار "
            "می‌کنن، برای مثال: \u200f10م، \u200f10m، \u200f10b.\n",
            services.RULES_TEXT)

    def test_rules_end_with_standing_cat(self):
        # Saeed 2026-12-22 03:22: last rules line «بازی کنین و
        # لذت ببرین» with his standing Meowie-pack cat before
        # it (6037086549009506161). Only that 🐱 gets the
        # standing sticker; every other 🐱 keeps emoji_cat,
        # and the panel stays within Telegram's 50 cap.
        from app.premium import premium_entities
        self.assertTrue(services.RULES_TEXT.endswith(
            "\n\n🐱 بازی کنین و لذت ببرین"))
        ents = premium_entities(services.RULES_TEXT)
        self.assertLessEqual(len(ents), 50)
        self.assertEqual(ents[-1].custom_emoji_id,
                         "6037086549009506161")
        other = premium_entities("🐱 برداشت میوپوینت")
        self.assertEqual(other[0].custom_emoji_id,
                         "5818862056723455339")

    def test_bank_guide_has_no_added_amount_explanation(self):
        # Saeed 2026-12-22 02:45: «این توضیح اضافه ای که تو راهنما
        # بانک کردی پاک کن» and 02:47: «پنل راهنما بانک مثل اولش
        # بشه» — deposit guide is back to its original text from
        # before the 2026-12-22 amount explanations; the withdraw
        # panel keeps its own line.
        guide = services.deposit_guide_text()
        self.assertIn("3️⃣ مبلغ و شماره حساب واسطه رو با هم بفرست. "
                      "برای مثال:\n5m ", guide)
        self.assertIn("ثبت تراکنش 5m تا ادمین بررسی کنه.", guide)
        self.assertNotIn("10b", guide)
        self.assertNotIn("\u200f", guide)
        self.assertNotIn("(مبلغ کوتاه", guide)
        self.assertNotIn("(برای مثال:", guide)
        bank_rules = services.RULES_TEXT.split("🏦 بانک")[1] \
            .split("💸 انتقال")[0]
        self.assertNotIn("مبلغ برداشت رو کوتاه", bank_rules)
        self.assertIn("مبلغ رو کوتاه هم می‌تونی بنویسی",
                      services.withdraw_text("100030009000", 0,
                                             "250000"))

    def test_other_amount_texts_explain_forms(self):
        self.assert_forms(services.AMOUNT_PROMPT)
        self.assert_forms(services.transfer_usage_text())
        # deposit guide restored to its original text (Saeed
        # 2026-12-22 02:47), no short-amount forms there
        self.assert_forms(services.RULES_TEXT)
        self.assert_forms(handlers._mini_game_text("dice"))
        # error messages / guides in handlers source
        for needle in ("قمار 10م", "قمار 10m", "قمار 10b",
                       "انتقال میو پوینت 10b", "ثبت تراکنش 10b",
                       "اصلاح موجودی +10b",
                       "مبلغ برداشت رو درست بفرست، برای مثال: "
                       "\\u200f5000000، \\u200f10م، \\u200f10m، "
                       "\\u200f10b"):
            self.assertIn(needle, HANDLERS, needle)

    def test_every_amount_retry_explains_forms(self):
        # Saeed 2026-12-22 01:43: «همه توضیحات داشته باشن» — retry
        # prompts that ask for an amount again carry the hint too.
        self.assert_forms(handlers.AMOUNT_HINT)
        self.assert_forms(handlers._min_entry_text())
        for needle in ("یه مبلغ دیگه در جواب همون پنل بفرست 👇\\n"
                       "{AMOUNT_HINT}",
                       "یه مبلغ بالاتر در جواب همین پنل بفرست 👇\\n"
                       "{AMOUNT_HINT}",
                       "ثبت تراکنش 10b",
                       "حداقل واریز",
                       "حداقل انتقال"):
            self.assertIn(needle, HANDLERS, needle)
        # both withdrawal insufficient-balance retries
        self.assertEqual(HANDLERS.count(
            "یه مبلغ کمتر در جواب همین پنل بفرست 👇\\n{AMOUNT_HINT}"), 2)


    def test_no_persian_digits_or_million_billion_explaining(self):
        import re
        texts = {
            "withdraw": services.withdraw_text("100030009000", 0,
                                               "250000"),
            "rules": services.RULES_TEXT,
            "menu": services.MENU_TEXT,
            "amount_prompt": services.AMOUNT_PROMPT,
            "transfer": services.transfer_usage_text(),
            "deposit_guide": services.deposit_guide_text(),
            "mini_game": handlers._mini_game_text("dice"),
            "amount_hint": handlers.AMOUNT_HINT,
            "min_entry": handlers._min_entry_text(),
            "mode_2": services.mode_label("2"),
            "mode_2v2": services.mode_label("2v2"),
        }
        for name, txt in texts.items():
            self.assertIsNone(re.search(r"[۰-۹٪٬]", txt),
                              f"{name}: {txt!r}")
            self.assertNotRegex(txt, r"یعنی\s*[0-9۰-۹]*\s*(میلیون|میلیارد)",
                                name)
        for src in (HANDLERS, SERVICES):
            self.assertNotIn("یعنی ۱۰ میلیون", src)
            self.assertNotIn("یعنی ۱ میلیارد", src)
        # team buttons / labels are Latin digits now
        for needle in ("🔥 تیم 1", "🔥 تیم 2", "تیمی 2 به 2",
                       "دوئل | 2 تا 3 نفر", "حداکثر 5 تلاش",
                       "حداقل مبلغ شرط: 5,000,000",
                       "حداقل 1 سکه، کارمزد 10%"):
            self.assertIn(needle, HANDLERS + SERVICES, needle)
        # parser still accepts Persian-digit input
        self.assertEqual(handlers._parse_coin_amount("۱۰م"),
                         10_000_000)


if __name__ == "__main__":
    unittest.main()
