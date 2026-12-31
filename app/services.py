"""Game logic + user-facing Persian texts.

Restyled 2026-12-11 ~18:29 Tehran at Saeed's request: the bot must NOT
look like the reference Meo Love Casino it was cloned from. The texts
below are therefore NOT the screenshot-exact wording anymore — the
game rules (slot spin, 90/10 payout, tie refund, min entry 5,000,000)
are unchanged, only the look is new.

Appearance note (corrected 2026-12-11 ~18:42 Tehran): button colour
AND premium emoji are possible since Bot API 9.4 (2026-02-09) —
InlineKeyboardButton has ``style`` ('primary' blue, 'success'
green, 'danger' red; no hex) and ``icon_custom_emoji_id``, and a
bot may use custom emoji in messages it sends directly to private /
group / supergroup chats IF its owner has Telegram Premium (Saeed
does). The earlier claim here that Telegram gives bots no
button-colour setting was true for the old API, not 9.4. Needs
PTB >= 22.7 (requirements.txt: 22.8) and a client updated after
2026-02-09 to see colours/icons; older clients show the default
button and it still works. See handlers._btn() for the button
mapping, config.py for the premium emoji ids (filled 2026-12-11
~19:03 from Saeed's 7 packs — no 🎰 / ♠️ / ⚔️ in them, see the
comment there for the substitutes (♠️ has since been replaced by
🪙 as the suit symbol, Saeed 2026-12-11 ~21:00 — see config.py)
and app/premium.py for the message-text entities.
The current theme (from 2026-12-11 ~18:35, Saeed: «ظاهر رو خفن تر کن» after the first
dark-casino pass) is BLACK & GOLD VIP: 🪙 + 👑 + 💰 + ⚡, sharp
short lines, premium ➖ dividers, no pastel, no cute cat / sparkle /
diamond / fire spam, no «چرخ میو» / «میو کازینو» baby wording —
the game is now «چرخ شانس» in «MEOWIE CASINO».

Trigger rule (Saeed, 2026-12-11 ~18:37 Tehran): a table is started
ONLY by typing «قمار» — «میو کازینو» / «MEOWIE CASINO» is only the
bot's name, never a command. MENU_TEXT therefore carries no casino
name as a header, and on_text() redirects anyone who types it to
«بنویس: قمار» instead of opening a table.
"""
from __future__ import annotations

from . import db
from . import rules
from .config import fmt, settings
from .wheel import (ROUNDS_PER_PLAYER, decide_winner,
                    display_symbols_text, score_line, spin_result)


class MentionText(str):
    """A panel text carrying [(display_name, telegram_id), ...] for
    the player names inside it, in appearance order. handlers._ents
    turns them into text_mention entities so every name is tappable
    to that player's Telegram profile (Saeed 2026-12-17). Behaves
    as a plain str everywhere else; concatenation drops the
    mentions, so callers that join texts must re-wrap (see
    handlers._refresh_table)."""

    mentions: tuple = ()

    def __new__(cls, text, mentions=()):
        obj = super().__new__(cls, text)
        obj.mentions = tuple(mentions)
        return obj

# --- texts (restyled, not screenshot copies) ---------------------------------

# Entry panel (Saeed, 2026-12-17 ~16:14 Tehran, screenshot):
# bare «قمار» / «کازینو» opens THIS panel first — «کازینو میویی» /
# «لطفاً قمار مورد نظر را انتخاب کنید» with ONE full-width button
# underneath. His changes to the screenshot: the button is not
# just the slot wheel, it is «همه بازی‌ها» (🎮 premium game icon)
# and tapping it edits this same panel into MENU_TEXT +
# _menu_keyboard() (all games + private table/bank/history/
# profile/rules); the «گردونه شانس» line is replaced by
# «🎮 همه بازی‌های کازینو» with the all-games sticker beside it,
# and the wheel-only player-limit/team lines are generalised to
# the full game list so they are not wrong for the mini games.
# Saeed 2026-12-18 msg 2168: the cat beside «کازینو میویی» is
# replaced by the premium 🤘 he sent (6037594033755268168,
# scoped in premium.py — the rules 🤘 keeps its own sticker).
# Msg 2174: the 🎮 on the other side of the title is replaced
# by the premium 🃏 he sent (5875308385238262342); the 🎮 on
# the «همه بازی‌های کازینو» line below stays.
# Msg 2186: swap only — 🃏 beside «کازینو», 🐱 beside «میویی»
# («ورق های بازی بیاد بغل کازینو / گربه بره بغل میویی /
# جاشون عوض بشه فقط»).
# Msg 2197 correction: beside «میویی» must be the premium 🤘
# sticker he sent («بغل میویی گفتم استیکر 🤘 باشه»), not the
# cat — so the title is 🃏 کازینو میویی 🤘.
# Msgs 2190/2192: «چرخ شانس» renamed «گردونه شانس»
# (entry list, menu button/header, rules, game label).
# Msg 2202 six-game sticker square was reverted by Saeed
# 2026-12-18 msg 2222 («این ۶ تا استیکر هم حذف بشن برگرده به
# حالت قبل»): back to the single 🎮 all-games line.
# Msg 2228: exact text he sent («اینطوری بشه») — the game list
# and bank/profile/rules lines hang off ┌ / └ under the 🎮 line.
ENTRY_TEXT = (
    "🃏 کازینو میویی 🤘\n"
    "\n"
    "❗ لطفاً قمار مورد نظر را انتخاب کنید 👇\n"
    "\n"
    "🎮 همه بازی‌های کازینو\n"
    "┌ گردونه شانس، تاس، بولینگ، بسکتبال، دارت، پنالتی و شیر یا خط\n"
    "└ بانک، پروفایل و قوانین هم توی همین پنله"
)

# Saeed 2026-12-18 msg 2276: دوئل/تیمی above the red divider,
# گردونه شانس at the top of the games list, above تاس.
MENU_TEXT = (
    "🆚 دوئل | 2 تا 3 نفر\n"
    "\n"
    "🤝 تیمی | 2 به 2\n"
    "➖➖➖➖➖➖➖➖➖➖\n"
    "🎰 گردونه شانس\n"
    "\n"
    "🎲 تاس\n"
    "\n"
    "🎳 بولینگ\n"
    "\n"
    "🏀 بسکتبال\n"
    "\n"
    "🎯 دارت\n"
    "\n"
    "🪙 شیر یا خط\n"
    "\n"
    "⚽ پنالتی\n"
    "➖➖➖➖➖➖➖➖➖➖"
)

# Rules panel fits Telegram's 50 custom-emoji/message cap
# (Saeed 2026-12-17 screenshot): it had 94 entities (6 dividers
# x10 + 22 red-ball ▶️ bullets he called ugly), so tail lines
# and stickers rendered plain. Now: one header divider, blank
# lines between sections, his six sent stickers (msgs
# 2020/2025) rotating as bullets = 48 entities (private-table +
# register-account lines 2026-12-17, support + one-table lines 2026-12-18),
# everything premium. Amount-short section + standing-cat
# closing line (2026-12-22) would make 51, so the header
# divider is 9 segments: exactly 50, nothing renders plain.
RULES_TEXT = (
    "✍️ قوانین کازینو میویی\n"
    "➖➖➖➖➖➖➖➖➖\n"
    "🎰 شروع میز\n"
    "🤘 با نوشتن «قمار» یا «کازینو» پنل باز می‌شه؛ «قمار مبلغ»، «کازینو مبلغ» یا «قمار همه» هم مستقیم میز دوئل می‌سازه (همه یعنی کل موجودیت). مبلغ رو کوتاه هم می‌تونی بنویسی، برای مثال: \u200fقمار 10م، \u200f10m، \u200f10b.\n"
    "🔡 حداقل مبلغ شرط 5,000,000 میوپوینته؛ سقف نداره، فقط به اندازه موجودیت.\n"
    "🔠 مبلغ شرط موقع ساخت میز و نشستن سر میز از حسابت کم می‌شه.\n"
    "🔢 میز 300 ثانیه اعتبار داره؛ اگه پر نشه یا هیچ‌کس پرتاب نکنه، ورودی همه برمی‌گرده؛ ولی اگه حریف پرتاب کنه و تو تا پایان 300 ثانیه پرتاب نکنی، ورودیت می‌سوزه و حریف برنده می‌شه و 90% کل جایزه رو می‌گیره. توی میز چندنفره و تیمی هم هرکی تا پایان مهلت پرتاب نکنه ورودیش می‌سوزه و برنده از بین پرتاب‌کرده‌ها مشخص می‌شه.\n"
    "🔣 سازنده تا قبل از اولین پرتاب می‌تونه میز رو ببنده و ورودی همه برگرده؛ بعد از پرتاب لغو نمی‌شه.\n"
    "🫅 هر بازیکن هم‌زمان فقط سر یک میز فعال می‌تونه باشه؛ تا میز فعلیت تموم نشه نمی‌تونی میز جدید بسازی یا سر میز دیگه‌ای بشینی.\n"
    "\n"
    "💰 مبلغ کوتاه\n"
    "🤘 دستورهای مبلغ کوتاه م، \u200fm، \u200fb همه جای بات کار می‌کنن، برای مثال: \u200f10م، \u200f10m، \u200f10b.\n"
    "\n"
    "🏆 برد و جایزه\n"
    "🫅 امتیاز بالاتر برنده‌ست.\n"
    "🤘 از کل جایزه 10% کمیسیون کم می‌شه و 90% به برنده می‌رسه.\n"
    "🔡 مساوی بشه، مبلغ شرط همه برمی‌گرده و پرتاب دوباره نداریم.\n"
    "🔠 هر بازیکن فقط یک پرتاب داره؛ پرتاب دوم حساب نمی‌شه.\n"
    "\n"
    "🎲 بازی‌ها\n"
    "🔢 گردونه شانس: دوئل، سه‌نفره و تیمی 2 به 2 (تیمی با مجموع امتیاز دو نفر)؛ با ریپلای 🎰 روی پنل میز.\n"
    "🔣 تاس، بولینگ، بسکتبال، دارت و پنالتی: دو نفره؛ با ریپلای ایموجی همون بازی روی پنل میز.\n"
    "🫅 شیر یا خط: دو نفره؛ سازنده شیر یا خط رو انتخاب می‌کنه و سکه خودکار می‌چرخه.\n"
    "🤘 میز خصوصی با رمز ساخته می‌شه؛ رمز رو توی گروه در جواب پنل میز بفرست، فقط کسی که رمز رو داره می‌تونه بشینه و برای هر میز حداکثر 5 تلاش داری.\n"
    "\n"
    "🏦 بانک\n"
    "🤘 حداقل واریز و برداشت 5,000,000 میوپوینته؛ کمتر از این مبلغ واریز نکنید.\n"
    "🔡 واریز: بانک میویی ⬅️ کارت به کارت میویی ⬅️ مبلغ و حساب واسطه ⬅️ تایید. بعد دوباره «بانک میویی» ⬅️ «تراکنش های اخیر» و پنلش رو توی گروه فوروارد کن تا درجا شارژ بشی. کارت‌به‌کارت رو فقط از حساب ثبت‌شده خودت انجام بده؛ اگه شارژ نشدی روی پنل فورواردشده ریپلای بزن و بنویس: ثبت تراکنش + مبلغ خودت (برای مثال: \u200fثبت تراکنش 10م، \u200fثبت تراکنش 10m، \u200fثبت تراکنش 10b) تا ادمین بررسی کنه.\n"
    "🔠 هر رسید فقط یک بار شارژ می‌شه و فقط پرداخت‌کننده می‌تونه ثبتش کنه؛ پنل یا رسید بقیه برای تو شارژ نمی‌شه و حساب ثبت‌شده هر نفر فقط مال خودشه.\n"
    "🔢 برداشت موقع ثبت از حسابت کم می‌شه، کارمزدش 250,000 میوپوینته و بعد از بررسی ادمین فقط به حساب ثبت‌شده خودت پرداخت می‌شه؛ رد بشه مبلغ برمی‌گرده.\n"
    "🔣 ثبت یا تغییر حساب: روی پنل «بانک میویی» ریپلای بزن و «ثبت حساب» یا «ثبت حساب میویی» یا «ثبت کارت» یا «ثبت کارت میویی» رو بفرست؛ شماره حساب رو دستی نفرست؛ اسم بازیکن تو پنل بانک باید با اسم خودش یکی باشه تا حسابش ثبت بشه.\n"
    "\n"
    "💸 انتقال\n"
    "🔣 روی پیام گیرنده ریپلای بزن و بنویس: \u200fانتقال میوپوینت 10,000,000 (مبلغ کوتاه، برای مثال: \u200f10م، \u200f10m، \u200f10b)\n"
    "🫅 حداقل انتقال 1 میوپوینته و سقف نداره.\n"
    "🤘 کارمزد انتقال 10% روی مبلغه و از فرستنده کم می‌شه؛ گیرنده مبلغ کامل رو می‌گیره.\n"
    "\n"
    "🔒 قوانین گروه\n"
    "🔡 شارژ فقط با فوروارد پنل «تراکنش های اخیر» بانک میویی انجام می‌شه؛ مبلغ تایپی به‌تنهایی شارژ نمی‌کنه و شارژ جعلی = بن.\n"
    "🔠 نتیجه بازی رو خود تلگرام تعیین می‌کنه؛ بات فقط امتیاز رو می‌خونه.\n"
    "🔢 لینک تبلیغاتی برای غیرادمین حذف می‌شه و کاربر بن‌شده از همه امکانات کازینو محرومه.\n"
    "🔣 پشتیبانی: از پروفایل «تیکت پشتیبانی» رو بزن و مشکلت رو بفرست؛ جواب تیکت توی پیوی بات برات میاد.\n"
    "\n"
    "🐱 بازی کنین و لذت ببرین"
)

GAME_LABELS = {
    "wheel": "🎰 گردونه شانس", "dice": "🎲 تاس", "bowling": "🎳 بولینگ",
    "basketball": "🏀 بسکتبال", "dart": "🎯 دارت",
    "coin": "🪙 شیر یا خط", "penalty": "⚽ پنالتی",
}
# Telegram dice emoji per game. Coin flip has no dice emoji — the bot
# flips it with secrets (restored 2026-12-14, «شیر یا خط» reachable again;
# football removed 2026-12-12 ~11:24 at Saeed request).
GAME_EMOJI = {
    "wheel": "🎰", "dice": "🎲", "bowling": "🎳",
    "basketball": "🏀", "dart": "🎯", "penalty": "⚽",
}


def game_label(game: str | None) -> str:
    return GAME_LABELS.get(game or "wheel", "🎰 گردونه شانس")


TX_LABELS = {
    "entry": "🎰 ورود به میز", "win": "👑 برد", "refund": "🔙 برگشت مبلغ شرط",
    "deposit": "💰 واریز بانک", "bank_deposit": "💰 واریز بانک",
    "charge": "💰 شارژ حساب", "withdraw": "💸 برداشت",
    "withdraw_refund": "🔙 برگشت برداشت",
    "transfer_out": "💸 انتقال به بازیکن", "transfer_in": "💰 انتقال از بازیکن",
    "transfer_fee": "🧾 کارمزد انتقال",
    "commission": "💼 کارمزد میز",
    "transfer_fee_income": "🧾 کارمزد انتقال (دریافتی)",
    "withdraw_fee_income": "🧾 کارمزد برداشت (دریافتی)",
}


def profile_text(st: dict) -> str:
    name = st.get("first_name") or st.get("username") or str(st["telegram_id"])
    win_rate = (st["wins"] * 100 // st["finished"]) if st["finished"] else 0
    per_game = st.get("per_game") or {}
    game_lines = "".join(
        f"\n{game_label(g)}: {played} بازی | 👑 {wins} برد"
        for g, (played, wins) in sorted(per_game.items()) if played)
    # Only TWO premium dividers here (header + per-game stats):
    # Telegram renders at most 50 custom-emoji entities per
    # message, and each 10-char divider costs 10. With four
    # dividers this panel had ~67 entities, so everything after
    # the 50th (mid last divider + all per-game stats) rendered
    # plain (Saeed 2026-12-17 screenshot). Two dividers + blank
    # lines keeps the worst case (all 6 games) at 49 entities:
    # every sticker AND both lines premium.
    return MentionText((
        f"👤 پروفایل {name} 🪙\n"
        "➖➖➖➖➖➖➖➖➖➖\n"
        f"💰 موجودی: {fmt(int(st['balance']))} میوپوینت\n"
        f"🏆 رتبه موجودی: #{st['rank']}\n"
        f"🏦 حساب بانکی: {'✅ ثبت شده' if st.get('bank_account') else '❌ ثبت نشده'}\n"
        "\n"
        f"🎮 بازی‌ها: {st['played']} (تمام‌شده: {st['finished']})\n"
        f"👑 برد: {st['wins']} | 💀 باخت: {st['losses']} | نرخ برد: {win_rate}%\n"
        f"💸 مجموع شرط‌ها: {fmt(st['wagered'])} میوپوینت\n"
        f"💰 مجموع بردها: {fmt(st['won'])} میوپوینت\n"
        f"🔥 بزرگ‌ترین برد: {fmt(st['biggest_win'])} میوپوینت\n"
        "\n"
        f"💰 واریز بانک: {fmt(st['deposits'])} ({st['deposit_count']} بار)\n"
        f"💸 برداشت: {fmt(st['withdrawn'])} ({st['withdraw_count']} بار)\n"
        f"📤 انتقال داده: {fmt(st['sent'])} | 📥 انتقال گرفته: {fmt(st['received'])}"
        + (f"\n➖➖➖➖➖➖➖➖➖➖\n🎲 آمار هر بازی:{game_lines}"
           if game_lines else "")
    ), [(name, st.get("telegram_id"))])


def history_text(rows: list[dict], bank_only: bool = False) -> str:
    title = "🏦 تاریخچه واریز و برداشت بانک" if bank_only else "🧾 تاریخچه حساب"
    if not rows:
        return f"{title} 🪙\n➖➖➖➖➖➖➖➖➖➖\nهنوز تراکنشی نداری."
    lines = [f"{title} 🪙", "➖➖➖➖➖➖➖➖➖➖"]
    for r in rows:
        label = TX_LABELS.get(r["kind"], r["kind"])
        amount = int(r["amount"])
        sign = "+" if amount >= 0 else "-"
        extra = ""
        if r.get("withdraw_no"):
            extra += f" #{r['withdraw_no']}"
        if r["kind"] == "withdraw":
            extra += {"approved": " ✅ تاییدشده", "rejected": " ❌ ردشده"}.get(
                r.get("review_status") or "", " ⏳ در صف بررسی")
        when = r["created_at"].strftime("%Y-%m-%d %H:%M") if r.get("created_at") else ""
        lines.append(
            f"{label}{extra}: {sign}{fmt(abs(amount))} میوپوینت\n"
            f"   موجودی بعدش: {fmt(int(r['balance_after']))} | {when}")
    return "\n".join(lines)


def tickets_text(rows: list[dict]) -> str:
    if not rows:
        return "تیکت‌های پشتیبانی 🪙\n➖➖➖➖➖➖➖➖➖➖\nتیکت باز نداری. ✅"
    lines = ["تیکت‌های باز پشتیبانی 🪙", "➖➖➖➖➖➖➖➖➖➖"]
    mentions = []
    for r in rows:
        name = r.get("first_name") or r.get("username") or str(r["user_id"])
        mentions.append((name, r["user_id"]))
        lines.append(f"#{r['id']} 👤 {name} ({r['user_id']})\n{r['message']}")
    return MentionText("\n".join(lines), mentions)

AMOUNT_PROMPT = (
    "مبلغ شرط رو با دکمه‌ها انتخاب کن 👇\n"
    "یا «مبلغ دلخواه» رو بزن و در جواب همین پنل مبلغ رو بفرست.\n"
    "برای مثال: \u200f5000000، \u200f10م، \u200f10m، \u200f10b"
)

COUNT_PROMPT = "حریف رو انتخاب کن."


def deposit_guide_text() -> str:
    """One deposit guide everywhere (Saeed, 2026-12-15: «راهنمای
    واریز رو درست کن»). Steps match the real flow: Meowie edits its
    panel into the receipt, so the player must ask for a FRESH
    «تراکنش های اخیر» panel and reply «ثبت تراکنش» to that."""
    return (
        "🪙 خزانه | شارژ میو پوینت\n"  # no crown beside میو پوینت (Saeed 2026-12-18)
        "➖➖➖➖➖➖➖➖➖➖\n\n"
        f"💳 شماره حساب واسطه: {settings.bank_account_number}\n"
        "👤 به نام: Mmd mehdi\n"
        "💰 حداقل واریز 5,000,000 میو پوینته؛ کمتر از این مبلغ واریز نکنید.\n\n"
        "1️⃣ توی همین گروه بنویس: بانک میویی\n"
        "2️⃣ روی دکمه «کارت به کارت میویی» بزن.\n"
        "3️⃣ مبلغ و شماره حساب واسطه رو با هم بفرست. برای مثال:\n"
        f"5m {settings.bank_account_number}\n"
        "4️⃣ اطلاعات رو بررسی کن و واریز رو تایید کن تا "
        "«تراکنش موفقیت آمیز بود» بیاد.\n"
        "5️⃣ دوباره توی گروه بنویس: بانک میویی و روی دکمه "
        "«تراکنش های اخیر» بزن.\n"
        "6️⃣ پنل تراکنش‌های اخیر بات Meowie (میویی) رو توی همین گروه "
        "فوروارد کن؛ خودکار خونده و درجا شارژ می‌شی.\n\n"
        "❗ کارت‌به‌کارت رو فقط از حساب ثبت شده ات انجام بده.\n"
        "❗ اگه شارژ نشدی، روی همون پنل تراکنش‌های اخیر که فوروارد زدی تو گروه ریپلای بزن و بنویس، برای مثال: "
        "ثبت تراکنش 5m تا ادمین بررسی کنه."
    )


def bank_text(bank_account: str | None = None,
              balance: int | None = None) -> str:
    """«بانک» panel (Saeed, 2026-12-17: player account number MUST
    appear in the bot text, everyone may see it — reverses his
    2026-12-12 no-account-number-in-bot-text rule). Compact like
    the reference panel he sent: own account + balance; deposit
    steps live behind the واریز button (deposit_guide_text)."""
    account = bank_account or "ثبت نشده"
    bal = fmt(int(balance)) if balance is not None else "0"
    return (
        "🏦 بانک کازینو\n"
        "➖➖➖➖➖➖➖➖➖➖\n"
        f"💳 شماره حساب: {account}\n"
        f"💰 موجودی شما: {bal} میو پوینت"
    )

def withdraw_text(bank_account: str | None = None,
                  balance: int | None = None,
                  fee: str | None = None) -> str:
    """«برداشت» panel (Saeed, 2026-12-17 photo: «اینم قسمت برداشت
    رو اینطوری کن») — destination account, withdrawable balance,
    minimum, then the reply prompt. The fee line stays (it is
    really deducted) in the same style; the photo had none."""
    account = bank_account or "ثبت نشده"
    bal = fmt(int(balance)) if balance is not None else "0"
    fee_txt = fee_display(fee)
    if fee and fee.strip().isdigit():
        fee_txt = f"{fee_txt} میوپوینت"
    return (
        "🐱 برداشت میوپوینت 🪙\n\n"
        f"💳 شماره حساب مقصد:\n{account}\n"
        f"💰 موجودی قابل برداشت: {bal} میوپوینت\n\n"
        f"⚡ حداقل مبلغ برداشت: {fmt(settings.min_entry)} میوپوینت\n"
        f"💸 کارمزد برداشت: {fee_txt}\n\n"
        "❗ مبلغ برداشت رو در جواب همین پنل بفرست.\n"
        "مبلغ رو کوتاه هم می‌تونی بنویسی، برای مثال: \u200f10م، \u200f10m، \u200f10b."
    )


REGISTER_TX_TEXT = (
    "✅ درخواست شما ثبت شد.\n"
    "در حال بررسی تراکنش‌ها..."
)

# «راهنمای تغییر حساب بانک میویی» — screenshot Saeed sent
# 2026-12-12 ~09:18 Tehran (msg 1054). The account number is NEVER
# typed by hand and NEVER shown in bot text (Saeed 2026-12-12
# ~00:02): the player replies to the «بانک میویی» panel with one of
# «ثبت حساب» / «ثبت حساب میویی» / «ثبت کارت میویی» and the bot reads
# the number off that panel itself. Bottom list restarts at premium
# 1/2/3 keycaps from MeowieeeQ (Saeed 2026-12-17: the 1️⃣ sticker
# he sent, not the MeowieQ keycaps used for the steps above — see
# premium.py guide_keycap*).
CHANGE_ACCOUNT_GUIDE_TEXT = (
    "🏦 راهنمای تغییر حساب بانک کازینو\n\n"
    "1️⃣ داخل همین گروه بنویس: بانک میویی\n"
    "2️⃣ روی پنل «بانک میویی» که ربات می‌فرسته ریپلای بزن.\n"
    "3️⃣ یکی از این دستورها رو بفرست:\n"
    "1️⃣ ثبت حساب\n"
    "2️⃣ ثبت حساب میویی\n"
    "3️⃣ ثبت کارت میویی\n\n"
    "‼️ شماره حساب رو دستی نفرست؛ ربات اون رو از پنل بانک میویی می‌خونه."
)

REGISTER_ACCOUNT_COMMANDS = {"ثبت حساب", "ثبت حساب میویی",
                             "ثبت کارت", "ثبت کارت میویی"}


# --- انتقال میو پوینت ---------------------------------------------------------
# Saeed, 2026-12-12 ~08:48 Tehran (Meo Love Casino screenshot):
# reply to the recipient's message with «انتقال میو پوینت 10م» —
# 10م = 10,000,000 میو پوینت, minimum 1 coin (Saeed 2026-12-12
# ~08:56, lowered from 1,000,000), and a 10% fee is
# charged ON TOP to the sender (screenshot: 10,000,000 + 1,000,000
# fee = 11,000,000 deducted; the recipient gets the full amount).

def transfer_usage_text() -> str:
    """Shown when «انتقال میو پوینت ...» is not a reply to anyone."""
    return (
        "💸 انتقال میو پوینت 🪙\n"
        "➖➖➖➖➖➖➖➖➖➖\n"
        "روی پیام گیرنده ریپلای بزن و بنویس، برای مثال:\n"
        "\u200fانتقال میو پوینت 10م\n"
        "مبلغ کوتاه هم می‌شه، برای مثال: \u200f10م، \u200f10m، \u200f10b (\u200fانتقال میو پوینت 10b)\n"
        f"🔹 حداقل انتقال: {fmt(settings.transfer_min)} میوپوینت\n"
        f"🔹 کارمزد {settings.transfer_fee_percent}% روی مبلغه و از فرستنده کم می‌شه؛ "
        "گیرنده مبلغ کامل رو می‌گیره."
    )


def transfer_done_text(recipient_name: str, amount: int, fee: int,
                       total: int, new_balance: int,
                       recipient_id: int | None = None) -> str:
    """Transfer confirmation: recipient, amount, fee, total deducted
    from the sender, and the sender's new balance (screenshot shows
    the new sender balance too)."""
    return MentionText((
        "💸 انتقال انجام شد 🪙\n"
        "➖➖➖➖➖➖➖➖➖➖\n"
        f"👤 گیرنده: {recipient_name}\n"
        f"💰 مبلغ انتقال: {fmt(amount)} میوپوینت\n"
        f"🧾 کارمزد ({settings.transfer_fee_percent}%): {fmt(fee)} میوپوینت\n"
        f"💸 مجموع کسر از حسابت: {fmt(total)} میوپوینت\n"
        "➖➖➖➖➖➖➖➖➖➖\n"
        f"موجودی جدیدت: 💰 {fmt(new_balance)}"
    ), [(recipient_name, recipient_id)])


def admin_text(stats: dict, maintenance: bool, log_report: dict,
               mode: str, owner_id: int) -> str:
    """Admin panel («پنل مدیریت») — owner + admins only.

    ``mode`` is 'webhook' or 'polling'. ``stats`` comes from
    db.admin_stats(), ``log_report`` from logguard.log_dir_report().
    """
    from .logguard import format_bytes, format_uptime

    state = "در حال تعمیر (خاموش)" if maintenance else "روشن"
    return (
        "🪙 پنل مدیریت 👑\n"
        "➖➖➖➖➖➖➖➖➖➖\n"
        f"🤖 وضعیت بات: {state}\n"
        f"⏳ آپتایم: {format_uptime()}\n"
        f"🌐 حالت: {mode}\n"
        f"👥 کاربرها: {fmt(stats['users'])}\n"
        f"🎰 میزهای باز: {stats['open_tables']} | در حال بازی: {stats['playing_tables']}\n"
        f"💰 کل ورودی میزها: {fmt(stats['total_entry_volume'])} میوپوینت\n"
        f"💸 برداشت‌ها: {stats['withdrawals']}\n"
        f"🗂 لاگ‌ها: {log_report['files']} فایل، {format_bytes(log_report['bytes'])}\n"
        "➖➖➖➖➖➖➖➖➖➖\n"
        f"👑 مالک: {owner_id}\n"
        "ادمین‌ها رو از دکمه پایین مدیریت کن."
    )


def admin_list_text(admins: list[dict], owner_id: int) -> str:
    """Admin list screen for the panel."""
    lines = [
        "👑 ادمین‌های بات",
        "➖➖➖➖➖➖➖➖➖➖",
        f"👑 مالک: {owner_id} (همیشه ادمینه، حذف نمی‌شه)",
    ]
    if not admins:
        lines.append("— ادمین دیگه‌ای نیست —")
    for a in admins:
        lines.append(f"🔹 {a['telegram_id']} (اضافه‌کننده: {a['added_by']})")
    lines.append("➖➖➖➖➖➖➖➖➖➖")
    lines.append("برای اضافه کردن، دکمه «➕ اضافه کردن ادمین» رو بزن و آیدی عددی تلگرام رو در جواب پیام بفرست.")
    return "\n".join(lines)


def fee_display(value: str | None) -> str:
    """Show the withdrawal-fee value, or «تعیین نشده» while unset.

    The withdrawal fee is fixed at 250,000 میو پوینت (Saeed,
    2026-12-12 ~00:20 Tehran). A plain-digit value is
    shown with thousands separators (250000 -> 250,000); a percent
    like "1%" is shown as-is.
    """
    # Fixed at 250,000 everywhere (Saeed, 2026-12-17); any stored
    # value is ignored so no other fee can ever be shown.
    return fmt(250_000)


def admin_withdrawals_text(rows: list[dict], fee: str | None = None) -> str:
    """Latest withdrawals awaiting admin review.

    Each row carries review_status: NULL = pending (the panel
    renders ✅ / ❌ buttons for it), 'approved' / 'rejected'
    after an admin decided. A rejected withdrawal was already
    refunded to the player by db.review_withdrawal.
    Withdrawals are numbered sequentially from #1 (row['withdraw_no']
    from withdraw_no_seq — Saeed, 2026-12-12 ~00:16 Tehran, NOT the
    shared transactions id). Rows created before that column existed
    have withdraw_no NULL and show no number.
    """
    lines = ["💸 برداشت‌های اخیر", "➖➖➖➖➖➖➖➖➖➖"]
    if not rows:
        lines.append("— برداشتی ثبت نشده —")
    for r in rows:
        status = r.get("review_status")
        if status == "approved":
            mark = "✅ تایید شده"
        elif status == "rejected":
            mark = "❌ رد شده (برگشت خورد)"
        else:
            mark = "⏳ در انتظار بررسی"
        no = r.get("withdraw_no")
        num = f"#{no} " if no is not None else ""
        lines.append(
            f"🔹 {num}کاربر {r['user_id']}: {fmt(-int(r['amount']))} میوپوینت — {mark}"
        )
    lines.append("➖➖➖➖➖➖➖➖➖➖")
    lines.append(f"💸 کارمزد برداشت: {fee_display(fee)}")
    lines.append("مبلغ همون لحظه از موجودی کم شده؛ تایید یعنی پرداخت، رد یعنی برگشت به موجودی.")
    return "\n".join(lines)


def owner_withdrawal_text(user: dict, amount: int, fee_amount: int,
                          new_balance: int, withdraw_no: int) -> str:
    """Private-chat alert to the owner for a new withdrawal request.

    Saeed, 2026-12-14 ~18:00 Tehran: «هر کی درخواست برداشت داد بات
    بفرسته واسمون چک کنیم بعد دستی واریز کنیم» + «بات بفرسته تو
    پیوی» — the casino bot cannot pay out by itself, so every request
    is pushed to Saeed's private chat with everything he needs to
    check it and pay manually: who, how much, the fee, the net amount
    to pay, and the player's registered account number. The amount
    was already deducted from the player's balance by
    db.withdraw_deduct before this is sent.
    """
    name = user.get("first_name") or "—"
    username = user.get("username")
    who = f"{name} (@{username})" if username else name
    account = user.get("bank_account") or "ثبت نشده ⚠️"
    return MentionText((
        f"💸 درخواست برداشت جدید #{withdraw_no}\n"
        "➖➖➖➖➖➖➖➖➖➖\n"
        f"👤 {who}\n"
        f"🪪 آیدی: {user['telegram_id']}\n"
        f"💸 مبلغ درخواست: {fmt(amount)} میوپوینت\n"
        f"⚙️ کارمزد برداشت: {fmt(fee_amount)} میوپوینت\n"
        f"💰 مبلغ قابل پرداخت دستی: {fmt(amount - fee_amount)} میوپوینت\n"
        f"🏦 شماره حساب بازیکن: {account}\n"
        f"💰 موجودی بعد از برداشت: {fmt(new_balance)} میوپوینت\n"
        "➖➖➖➖➖➖➖➖➖➖\n"
        "مبلغ از موجودیش کم شده؛ چک کن و دستی واریز کن.\n"
        "تایید/رد: پنل مدیریت ⬅️ برداشت‌های اخیر"
    ), [(name, user.get("telegram_id"))])


def admin_fee_text(fee: str | None) -> str:
    """Withdrawal-fee settings screen for the admin panel.

    The fee is fixed at 250,000 میو پوینت everywhere (Saeed,
    2026-12-17); it cannot be changed from this panel.
    """
    return (
        "⚙️ کارمزد برداشت\n"
        "➖➖➖➖➖➖➖➖➖➖\n"
        f"💸 کارمزد برداشت: {fee_display(fee)}\n"
        "➖➖➖➖➖➖➖➖➖➖\n"
        "کارمزد برداشت ثابته و همیشه 250,000 میوپوینته."
    )


def admin_top_text(rows: list[dict]) -> str:
    """Top 10 players by balance — «🏆 برترین‌ها»."""
    lines = ["🏆 برترین بازیکن‌ها (بر اساس موجودی)", "➖➖➖➖➖➖➖➖➖➖"]
    if not rows:
        lines.append("— هنوز کاربری نیست —")
    titles = ["سلطان میوخل‌های کازینو", "پنجول‌طلایی میز",
              "میوخل همیشه‌بیدار", "پیشی شب‌زنده‌دار", "بچه‌پیشی میزنشین"]
    ranks = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣"]
    mentions = []
    for i, r in enumerate(rows[:5]):
        name = r.get("first_name") or r.get("username") or str(r["telegram_id"])
        mentions.append((name, r["telegram_id"]))
        lines.append(
            f"{ranks[i]} {name} ({r['telegram_id']}): 💰 {fmt(int(r['balance']))}"
        )
    lines.append("➖➖➖➖➖➖➖➖➖➖")
    return MentionText("\n".join(lines), mentions)


def admin_games_text(rows: list[dict]) -> str:
    """Last 10 finished tables — «🎲 بازی‌های اخیر»."""
    lines = ["🎲 بازی‌های اخیر", "➖➖➖➖➖➖➖➖➖➖"]
    if not rows:
        lines.append("— هنوز بازی تموم‌شده‌ای نیست —")
    mentions = []
    for r in rows:
        when = r["created_at"]
        when_s = str(when)[:16] if when is not None else "—"
        winner = r.get("winner_name") or r.get("winner_username")
        winner = winner or (str(r["winner_id"]) if r.get("winner_id") else "—")
        if r.get("winner_id"):
            mentions.append((winner, r["winner_id"]))
        lines.append(
            f"🔹 {mode_label(r['mode'])} | شرط {fmt(int(r['entry_amount']))}"
            f" | جایزه {fmt(int(r['prize']))} | برنده: {winner} | {when_s}"
        )
    lines.append("➖➖➖➖➖➖➖➖➖➖")
    return MentionText("\n".join(lines), mentions)


def admin_user_text(stats: dict) -> str:
    """One player's full picture — panel user lookup."""
    u = stats["user"]
    name = u.get("first_name") or u.get("username") or str(u["telegram_id"])
    lines = [
        "🔍 مشخصات کاربر",
        "➖➖➖➖➖➖➖➖➖➖",
        f"👤 نام: {name}",
        f"🪪 آیدی: {u['telegram_id']}",
    ]
    if u.get("username"):
        lines.append(f"📎 یوزرنیم: @{u['username']}")
    if u.get("bank_account"):
        lines.append(f"💳 شماره حساب: {u['bank_account']}")
    lines += [
        f"💰 موجودی: {fmt(int(u['balance']))} میوپوینت",
        f"🎰 بازی‌ها: {stats['games']}",
        f"💸 کل ورودی میزها: {fmt(stats['entry_volume'])} میوپوینت",
        f"💳 برداشت‌ها: {stats['withdrawals']} بار، "
        f"مجموع {fmt(stats['withdrawn_total'])} میوپوینت",
        f"وضعیت: {'مسدود شده' if stats['banned'] else 'عادی'}",
        "➖➖➖➖➖➖➖➖➖➖",
    ]
    return MentionText("\n".join(lines), [(name, u["telegram_id"])])


def admin_bans_text(rows: list[dict]) -> str:
    """Banned users list for the panel."""
    lines = ["کاربرهای مسدودشده", "➖➖➖➖➖➖➖➖➖➖"]
    if not rows:
        lines.append("— کسی مسدود نیست —")
    for r in rows:
        reason = f" — {r['reason']}" if r.get("reason") else ""
        lines.append(
            f"🔹 {r['telegram_id']} (توسط {r['banned_by']}){reason}"
        )
    lines.append("➖➖➖➖➖➖➖➖➖➖")
    lines.append("برای مسدود کردن، دکمه «➕ مسدود کردن» رو بزن و آیدی رو در جواب پیام بفرست.")
    return "\n".join(lines)


# --- لیدربرد -----------------------------------------------------------------
# Saeed, 2026-12-11 ~23:41 Tehran: the reference bot's leaderboard
# panel (screenshot: «🏆 لیدربرد کازینو — کدوم لیدربرد رو می‌خوای
# ببینی میوخل؟» with 4 categories). Trigger is bare «لیدربرد»
# (he first said «لیدربرد میویی», then corrected to bare «لیدربرد»
# at ~23:47). Visible to group members + admins + owner — NOT
# public outside Saeed's group, NOT admin-only. The panel header
# keeps the screenshot wording; the category lists are ours.

LEADERBOARD_TEXT = (
    "🏆 لیدربرد کازینو\n"
    "➖➖➖➖➖➖➖➖➖➖\n"
    # Saeed 2026-12-24: premium ❗ (5818716826699307883, the
    # existing emoji_exclaim) before «کدوم لیدربرد», and premium
    # 👇 (5872846501394260078, the existing emoji_down) after the
    # «؟» beside «میوخل».
    "❗ کدوم لیدربرد رو می‌خوای ببینی میوخل؟ 👇"
)


def _lb_lines(title: str, rows: list[dict], value,
              me: dict | None = None, me_value=None,
              me_empty: str | None = None,
              titles: list[str] | None = None,
              subtitle: str | None = None) -> str:
    """Shared top-5 renderer for all 4 leaderboard categories.

    Saeed, 2026-12-17: 5 people only, rank titles exactly as in the
    reference screenshot he sent (msg 1974): 1 سلطان میوخل‌های کازینو,
    2 پنجول‌طلایی میز, 3 میوخل همیشه‌بیدار, 4 پیشی شب‌زنده‌دار,
    5 بچه‌پیشی میزنشین — clean spacing between players.

    Layout (Saeed, 2026-12-17): people are spaced apart with a blank
    line between entries instead of being packed together, and every
    name sits on the same side in the same column whether it is
    Persian or English. Two bidi controls make that hold in Telegram:
    a leading RLM (U+200F) forces each line to be an RTL paragraph, so
    the rank always starts at the right edge, and the name is wrapped
    in FSI/PDI (U+2068/U+2069) so an English name is isolated inside
    that RTL line instead of flipping the whole line to LTR (which
    used to throw English names to the left and Persian ones to the
    right). The amount goes on its own line under the name so long
    names never collide with the numbers. Bidi controls / newlines
    inside a display name are stripped so a crafted name cannot break
    the layout for everyone else.
    """
    rlm, fsi, pdi = "\u200f", "\u2068", "\u2069"
    lines = [title, "➖➖➖➖➖➖➖➖➖➖"]
    if subtitle:
        lines.append(subtitle)
    lines.append("")
    if not rows:
        lines.append("— هنوز کسی نیست —")
    if titles is None:
        titles = ["سلطان میوخل‌های کازینو", "پنجول‌طلایی میز",
                  "میوخل همیشه‌بیدار", "پیشی شب‌زنده‌دار", "بچه‌پیشی میزنشین"]
    ranks = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣"]
    mentions = []
    for i, r in enumerate(rows[:5]):
        raw = r.get("first_name") or r.get("username") or str(r["telegram_id"])
        name = "".join(
            ch for ch in str(raw)
            if ch not in "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\u200e\u200f\r\n"
        ).strip() or str(r["telegram_id"])
        if i:
            lines.append("")
        mentions.append((name, r["telegram_id"]))
        lines.append(f"{rlm}{ranks[i]} {titles[i]} : {fsi}{name}{pdi}")
        # No ↳ arrow before the value (Saeed 2026-12-17, all 4
        # leaderboard categories).
        lines.append(f"{rlm}{value(r)}")
    lines.append("")
    lines.append("➖➖➖➖➖➖➖➖➖➖")
    if me is not None:
        # Saeed, 2026-12-17 (msg 2067 screenshot): the reference
        # leaderboard ends with the viewer's own rank + value,
        # «رتبه شما : 85 (90,000 میوپوینت)». me={} = not ranked yet.
        # me_empty (میولدارها, msg 2080) also covers a ranked viewer
        # whose value is 0 — zero balance means «هنوز انبارت خالیه»,
        # not a rank.
        if me.get("rank") and not (me_empty and int(me["value"]) == 0):
            lines.append(
                f"{rlm}✨ رتبه شما : {fmt(int(me['rank']))} "
                f"({me_value(int(me['value']))})"
            )
        elif me_empty:
            lines.append(f"{rlm}{me_empty}")
        else:
            lines.append(f"{rlm}✨ رتبه شما : — (هنوز رکوردی نداری)")
    return MentionText("\n".join(lines), mentions)


def leaderboard_winners_text(rows: list[dict], me: dict | None = None) -> str:
    """🏆 شکارچی‌های برد — most wins (count of 'win' credits).

    Saeed, 2026-12-17 (msg 2070 screenshot): each line reads
    «🏆 شکار برد : 1,096 برد» and the ranking is by win count,
    not by total amount won; رتبه شما value is in برد too.
    """
    return _lb_lines(
        "🏆 لیدربرد پیشی‌های میویی 🐱",
        rows,
        lambda r: f"🏆 شکار برد : {fmt(int(r['wins']))} برد",
        me=me, me_value=lambda v: f"{fmt(v)} برد",
        titles=["شاه‌پنجول شانس", "پیشی افسانه‌ای", "میوخل خوش‌شانس",
                "گربه‌ی هفت‌جون", "پیشی شانسی محله"],
        subtitle="🏆 شکارچی‌های برد : پیشی‌هایی که پنجولشون همیشه برنده‌ست 🐱",
    )


def leaderboard_games_text(rows: list[dict], me: dict | None = None) -> str:
    """🎰 پرقمارترین‌ها — most games played."""
    return _lb_lines(
        "🏆 لیدربرد پیشی‌های میویی 🐱",
        rows,
        # Saeed 2026-12-17: his 🤘 premium sticker beside the line
        # (custom_emoji_id 6037086549009506161, rule_bullet1). Label
        # back to «پنجول‌زدن‌ها» per msg 2074 screenshot — «شکار برد»
        # is now the شکارچی‌های برد line (msg 2070).
        lambda r: f"🐾 پنجول‌زدن‌ها : {fmt(int(r['games']))} بار",
        me=me, me_value=lambda v: f"{fmt(v)} بار",
        subtitle="🎰 پرقمارترین پیشی‌ها : پیشی‌هایی که از پای میز جُم نمی‌خورن 🐾",
    )


def leaderboard_rich_text(rows: list[dict], me: dict | None = None) -> str:
    """🪙 میولدارها — richest by current balance.

    Saeed, 2026-12-17 (msg 2080 screenshot): each line reads
    «🪙 انبار میوپوینت : 200,000,000 میوپوینت»; the viewer's own
    line at the bottom is «رتبه شما : هنوز انبارت خالیه» while
    their balance is zero, and their rank + amount once they
    have a balance.
    """
    return _lb_lines(
        "🏆 لیدربرد پیشی‌های میویی 🐱",
        rows,
        lambda r: f"🪙 انبار میوپوینت : {fmt(int(r['balance']))} میوپوینت",
        me=me, me_value=lambda v: f"{fmt(v)} میوپوینت",
        me_empty="✨ رتبه شما : هنوز انبارت خالیه 😸",
        titles=["شاه‌میولدارها", "میولدارِ اعظم", "پیشیِ پول‌دارِ محله",
                "میوخل پس‌اندازکن", "پیشی ماهی جمع‌کن"],
        subtitle="🪙 میولدارهای میویی : پیشی‌هایی که انبار ماهی‌شون از همه پُره 🐱",
    )


def leaderboard_whales_text(rows: list[dict], me: dict | None = None) -> str:
    """💰 دل‌گنده‌ها — biggest bettors by TOTAL entry volume wagered.

    Saeed, 2026-12-17 (msg 2083 screenshot): each line reads
    «💰 پای میز ریخته : 212,988,260,485 میوپوینت» (no table count),
    and the viewer's rank at the bottom is by that same total
    wagered — db.leaderboard_rank("whales") sums 'entry' rows,
    it is not the current balance.
    """
    return _lb_lines(
        "🏆 لیدربرد پیشی‌های میویی 🐱",
        rows,
        lambda r: f"💰 پای میز ریخته : {fmt(int(r['volume']))} میوپوینت",
        me=me, me_value=lambda v: f"{fmt(v)} میوپوینت",
        titles=["پادشاه ریسک‌پیشی‌ها", "میوخل دل‌گنده", "پیشی بی‌باک",
                "میولدارِ جسور", "گربه‌ی پرجرئت"],
        subtitle="💰 دل‌گنده‌های میز : پیشی‌هایی که بی‌ترس میوپوینت پای میز می‌ریزن 🐱",
    )


def setup_text(entry: int | None, mode: str | None, awaiting: str | None) -> str:
    # Saeed 2026-12-30 layout: «میز قمار را بچینید ❗ / مبلغ ورودی:
    # ... / تعداد بازیکن: 2 (2 پیشی) یا 3 (3 پیشی) یا 2 Vs 2
    # (4 پیشی)». While choosing, the prompt line is exactly his:
    # amount -> «شما درحال تعیین مبلغ ورودی گردونه می‌باشید. لطفا
    # مبلغ ورودی را در جواب همین پنل وارد کنید.»; count -> «شما
    # درحال تعیین تعداد بازیکن می‌باشید.»
    entry_line = (
        f"مبلغ ورودی: {fmt(entry)} میوپوینت" if entry
        else "مبلغ ورودی: تعیین نشده"
    )
    count_names = {"2": "2 (2 پیشی)", "3": "3 (3 پیشی)",
                   "2v2": "2 Vs 2 (4 پیشی)"}
    count_line = (
        f"تعداد بازیکن: {count_names[mode]}" if mode in count_names
        else "تعداد بازیکن: تعیین نشده"
    )
    text = (
        "🪙 🎰 گردونه شانس 👑\n"
        "➖➖➖➖➖➖➖➖➖➖\n"
        "میز قمار را بچینید ❗\n\n"
        f"{entry_line}\n"
        f"{count_line}"
    )
    if awaiting == "amount":
        text += ("\n\nشما درحال تعیین مبلغ ورودی گردونه می‌باشید. "
                 "لطفا مبلغ ورودی را در جواب همین پنل وارد کنید.")
    elif awaiting == "count":
        text += "\n\nشما درحال تعیین تعداد بازیکن می‌باشید."
    return text


def mode_label(mode: str) -> str:
    return {"2": "دوئل | 2 نفره", "3": "سه‌نفره", "2v2": "تیمی 2 به 2"}[mode]


async def _names(user_ids: list[int]) -> dict[int, str]:
    async with db.pool().acquire() as conn:
        rows = await conn.fetch(
            "SELECT telegram_id, username, first_name FROM users WHERE telegram_id = ANY($1)",
            user_ids,
        )
    out = {}
    for r in rows:
        out[int(r["telegram_id"])] = r["first_name"] or r["username"] or str(r["telegram_id"])
    return out


async def table_text(table: dict) -> str:
    players = await db.get_players(table["id"])
    need = await db.required_players(table["mode"])
    names = await _names([int(p["user_id"]) for p in players])
    game = table.get("game") or "wheel"
    # Saeed 2026-12-14: the whole game lives in ONE panel — setup,
    # table, scores and the winner are edits of the same message,
    # never new panels. So a finished table reads «تمام شد» in
    # that same panel instead of «باز شد».
    header = (
        f"🏆 میز {game_label(game)} تمام شد! 🪙"
        if table["status"] == "finished"
        else f"🔥 میز {game_label(game)} باز شد! 🪙"
    )
    lines = [
        header,
        f"⚔️ حریف‌ها: {mode_label(table['mode'])}",
        f"👑 جایزه: {fmt(int(table['prize']))} میوپوینت",
        f"💸 مبلغ شرط: {fmt(int(table['entry_amount']))} میوپوینت",
        "",
    ]
    by_slot = {int(p["slot"]): p for p in players}
    mentions = []
    for i in range(need):
        # Players are shown by their SLOT, not list position: in 2v2
        # a team-2 joiner (slot 3) must not render as player 2 while
        # slot 2 is still empty.
        p = by_slot.get(i + 1)
        if p is not None:
            name = names.get(int(p["user_id"]), str(p["user_id"]))
            mentions.append((name, int(p["user_id"])))
            medal = "1️⃣" if i == 0 else "2️⃣" if i == 1 else "3️⃣" if i == 2 else "4️⃣"
            team = f" (تیم {p['team']})" if table["mode"] == "2v2" else ""
            lines.append(f"{medal} {name}{team} 🪙")
            if game == "coin":
                side = (table.get("coin_side") or "شیر") if i == 0 else \
                    ("خط" if (table.get("coin_side") or "شیر") == "شیر" else "شیر")
                lines.append(f"🪙 انتخاب: {side}")
            elif game in GAME_EMOJI and game != "wheel":
                emoji = GAME_EMOJI[game]
                lines.append(f"{emoji} امتیاز: {p['total_score']}" if p["rounds"]
                             else f"{emoji} امتیاز: ...")
            else:
                lines.append(score_line(list(p["rounds"])))
        else:
            medal = "1️⃣" if i == 0 else "2️⃣" if i == 1 else "3️⃣" if i == 2 else "4️⃣"
            team = f" (تیم {1 if i < 2 else 2})" if table["mode"] == "2v2" else ""
            lines.append(f"{medal} ...{team} 🪙")
            if game == "coin":
                side = "خط" if (table.get("coin_side") or "شیر") == "شیر" else "شیر"
                lines.append(f"🪙 انتخاب: {side}")
            elif game in GAME_EMOJI and game != "wheel":
                lines.append(f"{GAME_EMOJI[game]} امتیاز: ...")
            else:
                lines.append("امتیاز: ...")
        lines.append("")
    if table["status"] == "open":
        lines.append(f"این میز فقط {settings.table_ttl_seconds} ثانیه اعتبار دارد...")
    if table["status"] == "playing":
        lines.append(
            f"⏰ مهلت بازی {settings.table_ttl_seconds} ثانیه از شروع میزه؛ "
            "اگه هیچ‌کس پرتاب نکنه ورودی همه برمی‌گرده؛ اگه حریف پرتاب کنه و تو نکنی، ورودیت می‌سوزه.")
        if game == "coin":
            lines.append("🔥 بازی شروع شد! سکه در حال چرخیدن است... 🪙")
        elif game in GAME_EMOJI and game != "wheel":
            emoji = GAME_EMOJI[game]
            lines.append("🔥 بازی شروع شد! هر بازیکن با ریپلای کردن همین پیام "
                         f"و فرستادن {emoji} یک بار بازی می‌کند؛ امتیاز بزرگ‌تر برنده است.")
        else:
            lines.append(
                "🔥 بازی شروع شد! هر بازیکن با ریپلای کردن همین پیام "
                "و فرستادن 🎰 یک بار چرخ را می‌چرخاند."
            )
    return MentionText("\n".join(lines).strip(), mentions)


_PLAIN_GAME_NAMES = {
    "wheel": "گردونه شانس", "dice": "تاس", "bowling": "بولینگ",
    "basketball": "بسکتبال", "dart": "دارت", "coin": "شیر یا خط",
    "penalty": "پنالتی",
}
_KEYCAPS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣"]


def result_text(table: dict, players: list[dict], names: dict[int, str],
                winner_ids: list[int], amount_each: int,
                commission: int, note: str | None = None) -> str:
    """Finished-table result, layout per Saeed's photo 2026-12-17
    ~15:47 layout. Title per Saeed 2026-12-18 msg 2280 (not
    «نتیجه قمار تموم شده»): «قمار ( دارت ) با موفقیت به اتمام
    رسید🎯» — game name in parentheses and that game's own emoji
    at the end, for every game. Then «مبلغ ورودی / مبلغ دریافتی /
    حق واسطه», each player numbered with «امتیاز: N | نمادها»,
    ending «👑 میوخلی که برنده شد: …» / «پیشی نوب بازنده؛ …».
    Edited into the SAME main table panel by the caller (Saeed
    2026-12-18), never a new panel. Empty winner_ids = tie
    (entries refunded, nobody won/lost)."""
    game = table.get("game") or "wheel"
    game_emoji = GAME_EMOJI.get(game, "🪙" if game == "coin" else "🎰")
    lines = [
        f"قمار ( {_PLAIN_GAME_NAMES.get(game, 'گردونه شانس')} ) "
        f"با موفقیت به اتمام رسید{game_emoji}",
    ]
    if note:
        lines.append(note)
    lines += [
        "",
        f"💰 مبلغ ورودی: {fmt(int(table['entry_amount']))} میوپوینت",
    ]
    if winner_ids:
        each = " (برای هر برنده)" if len(winner_ids) > 1 else ""
        lines += [
            f"🏆 مبلغ دریافتی: {fmt(amount_each)} میوپوینت{each}",
            f"💸 حق واسطه: {fmt(commission)} میوپوینت",
        ]
    else:
        lines.append("⚖️ مساوی شد؛ مبلغ ورودی به همه بازیکنان برگشت.")
    ordered = sorted(players, key=lambda p: int(p.get("slot") or 0))
    mentions = []
    for i, p in enumerate(ordered):
        name = names.get(int(p["user_id"]), str(p["user_id"]))
        mentions.append((name, int(p["user_id"])))
        keycap = _KEYCAPS[i] if i < len(_KEYCAPS) else f"{i + 1}."
        lines += ["", f"{keycap} بازیکن: {name}"]
        rounds = p.get("rounds") or []
        symbols = ""
        if rounds and isinstance(rounds[0], dict):
            symbols = display_symbols_text(
                rounds[0].get("symbols_text") or "")
        score = f"🐱 امتیاز: {p['total_score']}"
        lines.append(f"{score} | {symbols}" if symbols else score)
    if winner_ids:
        winner_names = " و ".join(
            names.get(int(uid), str(uid)) for uid in winner_ids)
        loser_names = " و ".join(
            names.get(int(p["user_id"]), str(p["user_id"]))
            for p in ordered if int(p["user_id"]) not in winner_ids)
        mentions += [(names.get(int(uid), str(uid)), int(uid))
                     for uid in winner_ids]
        mentions += [(names.get(int(p["user_id"]), str(p["user_id"])),
                      int(p["user_id"]))
                     for p in ordered if int(p["user_id"]) not in winner_ids]
        lines += [
            "",
            f"👑 میوخلی که برنده شد: {winner_names}",
            f"💀 پیشی نوب بازنده؛ {loser_names}",
        ]
    return MentionText("\n".join(lines), mentions)


# --- game flow ---------------------------------------------------------------

async def finish_table(table: dict) -> tuple[list[dict], int, int] | None:
    """Pay the winner(s) and mark the table finished.

    Payout split (verified from the finished game, entry 6,892,335):
      pot = 13,784,670, winner receives 12,406,203 (90%),
      commission «حق واسطه» = 1,378,467 (10%).
    The table message shows «جایزه برنده» as the FULL pot; only the
    payout is split 90/10. For 2v2 the winning team splits the 90%
    equally. Returns (winners, amount_each, commission), or None
    when the table was already finished/refunded by someone else
    (nothing was paid by this call). The commission is credited to
    the owner in the same transaction (kind 'commission').
    Ties are NOT paid here: on a tie the caller refunds every
    player's entry instead (Saeed, 2026-12-11). Callers must
    ensure decide_winner() returns a single player, or a single team.
    """
    players = await db.get_players(table["id"])
    winners = decide_winner(players, table["mode"])
    pot = int(table["prize"])
    # rules.payout_split: indivisible remainder joins the commission
    # instead of vanishing, so winners + commission == pot exactly.
    amount_each, commission = rules.payout_split(
        pot, settings.commission_percent, len(winners))
    # ONE transaction guarded by the playing->finished status flip
    # (db.finish_table_atomic): winner payout AND the commission
    # credit to the owner land together, and a second finish call
    # (double spin handler, expiry race) pays nobody again.
    paid = await db.finish_table_atomic(
        table["id"], [int(w["user_id"]) for w in winners],
        amount_each, commission, settings.owner_id)
    if not paid:
        return None
    return winners, amount_each, commission


def payout_preview(pot: int) -> tuple[int, int]:
    """(winner_payout, commission) for a given full pot."""
    amount_each, commission = rules.payout_split(
        pot, settings.commission_percent, 1)
    return amount_each, commission


def all_spins_done(players: list[dict]) -> bool:
    return all(len(p["rounds"]) >= ROUNDS_PER_PLAYER for p in players)


async def play_one_spin(table_id: str, user_id: int, dice_value: int) -> dict | None:
    """Record one player's 🎰 slot spin (Telegram dice value 1-64).

    The spin is NOT generated here — Telegram generated it. We only
    decode it. Returns the updated player row or None.
    """
    return await db.record_spin(table_id, user_id, spin_result(dice_value))
