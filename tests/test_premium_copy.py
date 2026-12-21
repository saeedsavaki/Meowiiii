"""Premium-emoji + copy-button regression tests (Saeed, 2026-12-14).

Bank-panel screenshot: «درستش کن وقتی این کپی رو بزنم بره کلیپ بورد»
+ «این ایموجی هایی که پرمیوم نیستن چرا درست نمیکنی؟». Root causes:
the copy button was a callback (alert only), many sends passed no
entities= at all, many buttons passed no emoji= icon, and several
UI emojis had no premium id wired. These tests pin all four fixes.
"""
import ast
import pathlib
import sys
import types
import unittest

# Stub telegram/dotenv when not installed (premium.py only needs
# MessageEntity; config.py only needs load_dotenv).
try:
    import telegram  # noqa: F401
except ImportError:
    tg = types.ModuleType("telegram")

    class _ME:
        def __init__(self, type, offset, length, custom_emoji_id=None):
            self.type = type
            self.offset = offset
            self.length = length
            self.custom_emoji_id = custom_emoji_id

    tg.MessageEntity = _ME
    sys.modules["telegram"] = tg
try:
    import dotenv  # noqa: F401
except ImportError:
    de = types.ModuleType("dotenv")
    de.load_dotenv = lambda *a, **k: None
    sys.modules["dotenv"] = de

from app.premium import (code_entities, concept_for_button,  # noqa: E402
                         concept_for_text, premium_entities,
                         strip_leading_premium_emoji)

APP = pathlib.Path(__file__).resolve().parent.parent / "app"


class PremiumEntities(unittest.TestCase):
    def test_bank_panel_emojis_all_premium(self):
        txt = "💰 شارژ حساب 🪙\n1️⃣ بزن 2️⃣ بفرست ⚠️ ❗ کارت"
        ents = premium_entities(txt)
        self.assertEqual(len(ents), 6)
        raw = txt.encode("utf-16-le")
        got = [raw[e.offset * 2:(e.offset + e.length) * 2].decode("utf-16-le")
               for e in ents]
        self.assertEqual(got, ["💰", "🪙", "1️⃣", "2️⃣", "⚠️", "❗"])

    def test_new_concepts(self):
        txt = "🎲🎳🏀🎯💀😸⚡🎮🐱📎📦‼️"
        self.assertEqual(len(premium_entities(txt)), 12)

    def test_saeed_sent_premium_picks_2026_12_15(self):
        # Saeed sent these exact premium emojis in a copy of the
        # remaining-plain list: wave/pray/lock/envelope/chart/
        # prohibition are new, cross is his replacement pick, and
        # check/cat already matched his ids.
        txt = "👋🙏🔒✉️📊🚫❌✅🐱"
        ents = premium_entities(txt)
        self.assertEqual([e.custom_emoji_id for e in ents], [
            "5359595813578224654", "5981152945100562822",
            "6012628067468451853", "5253742260054409879",
            "6044084382174552276", "5309915312685070670",
            "5857415006022278161", "5830144944399981619",
            "5818862056723455339"])
        self.assertEqual(concept_for_text("🔒 میز خصوصی"), "lock")
        self.assertEqual(concept_for_text("👋 متن خوش‌آمد"), "wave")
        self.assertEqual(strip_leading_premium_emoji("🔒 میز خصوصی"),
                         "میز خصوصی")
        handlers = (APP / "handlers.py").read_text()
        self.assertIn("✉️ درخواست ثبت واریزت برای ادمین فرستاده شد",
                      handlers)

    def test_grape_lemon_premium_picks_2026_12_15(self):
        # Saeed sent premium 🍇/🍋 for the slot-result symbols.
        ents = premium_entities("🍇🍋")
        self.assertEqual([e.custom_emoji_id for e in ents],
                         ["5346099823743346885", "5219705713680463026"])
        self.assertEqual(concept_for_text("🍇"), "grape")
        self.assertEqual(concept_for_text("🍋"), "lemon")
        ents = premium_entities("7️⃣")
        self.assertEqual([e.custom_emoji_id for e in ents],
                         ["5884468176091094657"])
        # Saeed then sent premium B/A/R letters for BAR; they
        # attach to the emoji fallbacks, never Latin letters
        # (2026-12-22: Latin BAR stayed plain in the screenshot).
        # Logical order is reversed (®️🅰️🅱️) so the RTL panel
        # renders B-A-R; each letter keeps its own premium id.
        ents = premium_entities(
            "امتیاز: 1 | ®️🅰️🅱️ ®️🅰️🅱️ ®️🅰️🅱️")
        self.assertEqual(premium_entities("امتیاز: 1 | BAR"), [])
        self.assertEqual([e.custom_emoji_id for e in ents],
                         ["5328162635860948105", "5293991227513914037",
                          "5294446571356697709"] * 3)
        self.assertEqual(premium_entities("BARCODE"), [])
        # Saeed 2026-12-15 ~21:06 sent premium ➖➖➖ «این برای خط»:
        # the ━━━ divider is now a row of premium ➖ in every panel.
        ents = premium_entities("➖" * 10)
        self.assertEqual([e.custom_emoji_id for e in ents],
                         ["5301240299085906131"] * 10)
        self.assertEqual(concept_for_text("➖"), "line")
        for path in sorted(APP.glob("*.py")):
            self.assertNotIn("━", path.read_text(), path.name)
        # Saeed then sent premium 🔹 for the plain • list bullets.
        ents = premium_entities("🔹")
        self.assertEqual([e.custom_emoji_id for e in ents],
                         ["5287664371319722275"])
        self.assertEqual(concept_for_text("🔹"), "dot")
        for path in sorted(APP.glob("*.py")):
            self.assertNotIn('"• ', path.read_text(), path.name)

    def test_change_account_guide_keycaps_2026_12_17(self):
        # Saeed: bottom command list renumbered 4/5/6 -> 1/2/3 with
        # the MeowieeeQ keycap sticker he sent; the guide steps
        # above keep the MeowieQ keycaps.
        txt = ("1️⃣ داخل همین گروه بنویس: بانک میویی\n"
               "1️⃣ ثبت حساب\n"
               "2️⃣ ثبت حساب میویی\n"
               "3️⃣ ثبت کارت میویی\n")
        ents = premium_entities(txt)
        self.assertEqual([e.custom_emoji_id for e in ents], [
            "5845974321247297274",   # step 1: MeowieQ, unchanged
            "5823595033374237990",   # ثبت حساب: his MeowieeeQ 1️⃣
            "5825609592079393366",   # ثبت حساب میویی: MeowieeeQ 2️⃣
            "5825458508014821771"])  # ثبت کارت میویی: MeowieeeQ 3️⃣
        services = (APP / "services.py").read_text()
        self.assertIn('"1️⃣ ثبت حساب\\n"', services)
        self.assertIn('"2️⃣ ثبت حساب میویی\\n"', services)
        self.assertIn('"3️⃣ ثبت کارت میویی\\n\\n"', services)
        self.assertNotIn('"4️⃣ ثبت حساب', services)

    def test_concept_for_button_label(self):
        self.assertEqual(concept_for_text("🏆 برترین‌ها"), "trophy")
        self.assertIsNone(concept_for_text("کپی شماره حساب واسطه"))

    def test_no_emoji_buttons_get_pack_icons(self):
        # Saeed 2026-12-14 ~19:35: «دکمه برگشت تو دکمه شیشه ای
        # معمولیه ولی تو این پک یه دونه پریمیوم هست» — «بازگشت»
        # had no label emoji, so no premium icon was inferred.
        self.assertEqual(concept_for_button("بازگشت", "bank:guide_back"),
                         "back")
        self.assertEqual(concept_for_button("⬅️ برگرد", "admin:back"),
                         "back")
        self.assertEqual(concept_for_button("تیکت پشتیبانی", "prof:ticket"),
                         "ticket")
        self.assertEqual(
            concept_for_button("تیکت‌های پشتیبانی", "admin:tickets"),
            "ticket")
        self.assertEqual(concept_for_button("مسدودها", "admin:bans"),
                         "no_entry")
        self.assertIsNone(concept_for_button("کپی شماره حساب واسطه", ""))

    def test_last_plain_symbols_replaced(self):
        # 🎟/🗂/🪪/🔙 exist in MeowieQ/MeowieeeQ; the old plain
        # 📁🧹🆔⏱️🏁🗄️💾 must not reappear in UI strings.
        txt = "🎟🗂🪪🔙"
        self.assertEqual(len(premium_entities(txt)), 4)
        for path in sorted(APP.glob("*.py")):
            src = path.read_text()
            for line in src.splitlines():
                if line.lstrip().startswith("#"):
                    continue
                for plain in ("📁", "🧹", "🆔", "⏱", "🏁", "🗄", "💾"):
                    self.assertNotIn(plain, line,
                                     f"{path.name}: {line.strip()}")


class ButtonLabelStripAndBankInMenu(unittest.TestCase):
    """Saeed 2026-12-14 ~19:43-19:45: «بانک رو هم تو همین پنل قمار
    بزار» + screenshot «اینا رو نگاه کن هنوز معمولین» — the plain
    unicode emoji inside each button label rendered next to the
    premium icon, so _btn strips it when an icon is attached."""

    def test_strip_leading_plain_emoji(self):
        self.assertEqual(strip_leading_premium_emoji("🎰 چرخ شانس"),
                         "چرخ شانس")
        self.assertEqual(strip_leading_premium_emoji("⬅️ برگرد"), "برگرد")
        self.assertEqual(strip_leading_premium_emoji("🪙 5,000,000 میو پوینت"),
                         "5,000,000 میو پوینت")
        self.assertEqual(strip_leading_premium_emoji("بازگشت"), "بازگشت")

    def test_btn_strips_and_menu_has_bank(self):
        src = (APP / "handlers.py").read_text()
        self.assertIn("text = strip_leading_premium_emoji(text)", src)
        self.assertIn('_btn("🏦 بانک", "bank:open"', src)
        self.assertIn('data in ("bank:open", "bank:guide_back")', src)


class CodeEntities(unittest.TestCase):
    def test_account_number_tap_to_copy(self):
        txt = "💳 شماره حساب واسطه: 445566778899\n"
        ents = code_entities(txt, ("445566778899",))
        self.assertEqual(len(ents), 1)
        self.assertEqual(ents[0].type, "code")
        raw = txt.encode("utf-16-le")
        got = raw[ents[0].offset * 2:(ents[0].offset + ents[0].length) * 2]
        self.assertEqual(got.decode("utf-16-le"), "445566778899")


class NoSendWithoutEntities(unittest.TestCase):
    def test_every_send_has_entities(self):
        for path in sorted(APP.glob("*.py")):
            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Attribute)
                        and node.func.attr in ("reply_text", "send_message",
                                               "edit_message_text",
                                               "send_document")):
                    kws = {k.arg for k in node.keywords}
                    self.assertTrue(
                        "entities" in kws or "caption_entities" in kws,
                        f"{path.name}:{node.lineno} {node.func.attr} "
                        "without entities")


class CopyButton(unittest.TestCase):
    def test_bank_copy_is_real_copy_text(self):
        src = (APP / "handlers.py").read_text()
        self.assertIn("CopyTextButton(text=copy_text)", src)
        self.assertIn(
            '_copy_btn("کپی شماره حساب واسطه", settings.bank_account_number,',
            src)


class PanelButtonColours(unittest.TestCase):
    """Saeed 2026-12-14: «دکمه های پنل یه رنگ نباشن» — every panel
    mixes blue (primary) and green (success); red (danger) is only
    back/cancel/delete/ban/close. Telegram allows only these three
    button colours, no hex."""

    def _styles(self, func_name):
        tree = ast.parse((APP / "handlers.py").read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == func_name:
                styles = []
                for call in ast.walk(node):
                    if (isinstance(call, ast.Call)
                            and isinstance(call.func, ast.Name)
                            and call.func.id in ("_btn", "_copy_btn")):
                        for kw in call.keywords:
                            if kw.arg == "style" and isinstance(
                                    kw.value, ast.Constant):
                                styles.append(kw.value.value)
                return styles
        self.fail(f"{func_name} not found")

    def test_no_panel_is_one_colour(self):
        for func in ("_admin_keyboard", "_leaderboard_keyboard",
                     "_profile_keyboard", "_bank_keyboard",
                     "_menu_keyboard", "_setup_keyboard",
                     "_table_keyboard"):
            styles = self._styles(func)
            self.assertIn("primary", styles, func)
            self.assertIn("success", styles, func)
            self.assertGreaterEqual(len(set(styles)), 2, func)


if __name__ == "__main__":
    unittest.main()
