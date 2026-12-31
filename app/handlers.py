"""Telegram handlers — game flow (restyled 2026-12-11, see services.py).

Message flow (group):
  موجودی            -> «💰 موجودی شما:» + 🪙 <balance> button
  قمار              -> menu + 🎰 چرخ شانس button (trigger: قمار یا کازینو —
                       Saeed, 2026-12-11 ~23:48: anyone can open a table
                       with BOTH «قمار» and «کازینو», including
                       «کازینو <amount>» / «کازینو همه»)
  لیدربرد           -> leaderboard panel («🏆 لیدربرد کازینو») with 4
                       categories: شکارچی‌های برد / پرقمارترین‌ها /
                       میولدارها / دل‌گنده‌ها. Trigger is bare «لیدربرد»
                       (Saeed first said «لیدربرد میویی», corrected to
                       bare «لیدربرد» ~23:47). Visible to group members
                       + admins + owner — not public outside the group,
                       not admin-only; banned users are refused.
  [tap چرخ شانس]    -> setup panel, 💸 مبلغ شرط / ⚔️ حریف‌ها buttons
  [tap مبلغ شرط]    -> awaiting amount; user REPLIES to the panel
                            with a number (e.g. 5000000)
  [tap حریف‌ها]      -> buttons دوئل / سه‌نفره / تیمی ۲ به ۲
  [both set]        -> table is created automatically IN THE SAME
                       PANEL (the setup panel is edited into the table,
                       Saeed 2026-12-14 — no new panel/message); also
                       `کازینو` creates it if a complete draft exists
  قمار 5000000 / قمار همه -> shortcut: 2-player table, no setup panel
                       (entry must be >= MIN_ENTRY = 5,000,000)
  [tap پیوستن به میز قمار]  -> join (entry deducted atomically)
  [table full]      -> each player REPLYs to the table message with
                       the Telegram 🎰 slot-machine emoji, exactly ONCE.
                       Telegram rolls it (dice value 1-64); that value
                       IS the score, symbols are decoded from it.
  [all spins done]  -> winner announced IN THE SAME PANEL (edit of
                       the table message, Saeed 2026-12-14), 90% of pot
                       paid, 10% commission; tie -> entry refunded to
                       all players, also announced in that panel
  بانک                 -> deposit guide («🪙 شارژ میو پوینت») with
                       the intermediary account (445566778899, not the
                       reference bot's 864932348810) + 💰 شارژ حساب /
                       💸 برداشت / 🏦 تغییر شماره حساب / copy / back buttons.
                       شارژ shows the deposit steps; برداشت asks for an
                       amount (min 5,000,000) and DEDUCTS it from the
                       player's balance atomically, then registers the
                       request for admin review. تغییر شماره حساب asks
                       for the player's own account number (reply to the
                       prompt) and saves it via db.set_bank_account —
                       that is the registered account card-to-card must
                       come from, not the intermediary account.
                       («میو بانک» / card-to-card / «تراکنش های اخیر»
                       belong to the SEPARATE Meowie bank bot,
                       ../meowie-bank-bot/ — Saeed: «بانک جدا باشه»)
  ثبت تراکنش           -> reply to Meowie's successful card-to-card
                       receipt: amount read off the receipt and
                       credited ONCE (db.deposit_claims guard);
                       without a valid receipt reply, the original
                       «✅ درخواست شما ثبت شد. در حال بررسی...» text
  انتقال میو پوینت 10م  -> transfer میو پوینت to another player: REPLY to
                       the recipient's message with the command
                       («10م» = 10,000,000; plain number and «500k»
                       also parse). Minimum 1 coin (Saeed lowered it
                       from 1,000,000 on 2026-12-12 ~08:56); a 10% fee is
                       charged ON TOP to the sender, the recipient
                       gets the full amount (Saeed, 2026-12-12).
  /admin / پنل مدیریت  -> admin panel (owner + admins only): bot
                       status, admin list add/remove, maintenance
                       on/off toggle, log cleanup (see app/logguard.py),
                       withdrawal approve/reject (with refund on reject),
                       top players, recent games, user lookup, broadcast
                       (with confirm), ban/unban (see db.banned_users).
                       Maintenance mode stops game/bank commands for
                       everyone but admins until an admin turns it off.
                       A banned user cannot play, join, spin or use the
                       bank at all (admins keep working).

Admins as players (Saeed, 2026-12-12): bot admins can also use
ALL player features — games, bank, balance, profile, history,
transfer, tickets, leaderboard — in Saeed's group,
exactly like a normal player, besides the bot-settings features.
Private chat is OWNER-ONLY (Saeed, 2026-12-12 ~10:30 Tehran:
«ادمین هارو اونجا تو پیوی بات قفل کن»): admins are locked out
of the bot's private chat entirely — no player features and no
admin panel there; they use both in the group.

Privacy Mode must be OFF in the group, otherwise the bot never sees
`قمار` / `موجودی` typed by members. See README.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from telegram import (CopyTextButton,
                      InlineKeyboardButton, InlineKeyboardMarkup, Update)
from telegram.ext import ContextTypes

from . import db, logguard, redis_client as rds, rules, services
from .config import fmt, premium_emoji_id, settings
from .premium import (code_entities, concept_for_button, mention_entities,
                      premium_entities, strip_leading_premium_emoji)
from .wheel import ROUNDS_PER_PLAYER

log = logging.getLogger("meowie-bot-casino")

# Telegram's per-message entity ceiling; _ents caps the combined
# premium+mention+code list below it so an edit is never rejected
# for entity count alone.
MAX_ENTITIES = 100

FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _norm_digits(s: str) -> str:
    return s.translate(FA_DIGITS).replace(",", "").replace("٬", "").strip()


def _parse_amount(text: str) -> int | None:
    """Plain integer only — for IDs (user/ticket/tx), never money."""
    t = _norm_digits(text)
    if not re.fullmatch(r"\d+", t):
        return None
    try:
        value = int(t)
    except ValueError:
        return None
    return value if value <= 999_999_999_999_999_999 else None


def _parse_coin_amount(raw: str) -> int | None:
    """Money amount with optional shorthand (Saeed, 2026-12-12;
    میلیارد/b added 2026-12-22 «دستور 1b، 100b کلا کار کنه»):
    «1b»/«1B»/«1ب»/«1میلیارد» -> 1,000,000,000; «100b» ->
    100,000,000,000; «1.5b» -> 1,500,000,000;
    «10m»/«10م» -> 10,000,000; «1.5م» -> 1,500,000;
    «5000k»/«5000هزار» -> 5,000,000; «10000000» -> itself.
    Persian/Arabic digits and thousands separators are normalised
    first; «۱۰م» and «۱b» work too. Returns None when the text is
    not a whole positive amount (e.g. «1.2345k» = 1,234.5) or is
    over the 10**18 cap. Used for EVERY player/admin-typed amount:
    قمار entry, setup-panel reply, mini-games, private table,
    transfer, withdrawal, deposit claim/intent, balance adjust
    and the admin withdrawal-fee form. IDs never come here —
    _parse_amount stays plain-integer-only for those."""
    t = (_norm_digits(raw).replace(" ", "").lower()
         .replace("ي", "ی").replace("ك", "ک"))
    mult = 1
    for suffix, factor in (("میلیارد", 1_000_000_000),
                           ("میلیون", 1_000_000),
                           ("هزار", 1_000),
                           ("b", 1_000_000_000), ("ب", 1_000_000_000),
                           ("m", 1_000_000), ("م", 1_000_000),
                           ("k", 1_000)):
        if t.endswith(suffix):
            mult = factor
            t = t[: -len(suffix)]
            break
    if not re.fullmatch(r"\d+(?:\.\d+)?", t):
        return None
    try:
        value = Decimal(t) * mult
    except InvalidOperation:
        return None
    if value != value.to_integral_value() or value <= 0:
        return None
    if value > 10**18:  # prize = entry x4 must fit Postgres BIGINT
        return None
    return int(value)


# Saeed 2026-12-22: every amount prompt/retry explains the
# shorthand forms («همه توضیحات داشته باشن»). Each example is
# prefixed with RLM (U+200F): without it the bidi algorithm
# renders the example list inside an RTL sentence with
# 1b in the middle and the 10م token split apart
# (Saeed live test 2026-12-22 02:02: «1b چرا الان وسطه»).
# With RLM before every example the visual order is
# 10م first (right, next to «برای مثال:»), then 10m,
# then 1b last (left).
AMOUNT_HINT = "مبلغ کوتاه، برای مثال: \u200f10م، \u200f10m، \u200f10b"


async def _ensure_user(update: Update) -> dict | None:
    user = update.effective_user
    if user is None:
        return None
    return await db.ensure_user(user.id, user.username, user.first_name)


def _is_owner(user_id: int | None) -> bool:
    """True only for Saeed (OWNER_ID, 5842574486) — the bot's only owner."""
    return user_id is not None and int(user_id) == settings.owner_id


async def _is_admin(user_id: int | None) -> bool:
    """Owner OR an admin from the admins table (set via /admin)."""
    if user_id is None:
        return False
    return _is_owner(user_id) or await db.is_admin_in_db(int(user_id))


def _chat_is_allowed(chat_id) -> bool:
    """True when this group is one of Saeed's allowed groups.

    Saeed 2026-12-31: only the NEW group -1005798860911 by
    default; both previous groups are silent. An empty
    allowed_chat_ids (ALLOWED_CHAT_ID=0) means no group lock.
    Every gate (games, admin panel, leaderboard, welcome,
    auto-charge, private table, anti-spam) goes through here so
    they can never disagree about which group is live."""
    ids = getattr(settings, "allowed_chat_ids", ()) or ()
    if not ids:
        # No lock — or a settings object without the list (tests
        # stubbing allowed_chat_id only).
        single = getattr(settings, "allowed_chat_id", 0)
        return not single or int(chat_id) == int(single)
    return int(chat_id) in {int(i) for i in ids}


async def _admin_allowed(update: Update) -> bool:
    """May this user open the admin panel here?

    Owner always (including private). Other admins ONLY in Saeed's
    own group — private chat is owner-only, admins are locked out
    there entirely (Saeed, 2026-12-12 ~10:30 Tehran). Anywhere
    else (another group) the bot stays silent.
    """
    user = update.effective_user
    if user is None:
        return False
    chat = update.effective_chat
    if chat is None:
        return False
    if getattr(chat, "type", None) == "private":
        return _is_owner(int(user.id))
    # Group lock applies to the owner too: the panel must never open
    # in another group (Saeed: bot works only in his own group).
    if not _chat_is_allowed(chat.id):
        return False
    if _is_owner(int(user.id)):
        return True
    return await db.is_admin_in_db(int(user.id))


MAINTENANCE_TEXT = "بات در حال تعمیر است، لطفاً چند دقیقه دیگه برگرد."
BANNED_TEXT = "⛔ شما توسط ادمین مسدود شده‌اید."
ALREADY_AT_TABLE_TEXT = (
    "⛔ تو الان سر یه میز دیگه‌ای! اول اون بازی تموم بشه، "
    "بعد می‌تونی بری میز بعدی.")


async def _maintenance_blocked(update: Update) -> bool:
    """True when maintenance mode is on AND the user is not an admin.

    Admins keep working (panel, game, bank) so they can test and
    turn the bot back on; everyone else gets MAINTENANCE_TEXT.
    """
    if not await db.maintenance_on():
        return False
    user = update.effective_user
    return not await _is_admin(int(user.id) if user is not None else None)


def _allowed_chat(update: Update) -> bool:
    """Owner + own-group gate (Saeed, 2026-12-11 ~18:11 Tehran).

    The bot only answers in Saeed's own group and, in a private chat,
    only to Saeed himself. Group members in the allowed group can
    still play — this gate is about WHERE the bot works and WHO owns
    it, not about who can play. Anything else is ignored silently:
    the bot must not even reply in another group. While
    ALLOWED_CHAT_ID=0 (no group lock), group chats are not
    blocked — only private chats are owner-only already. Since
    2026-12-31 the only allowed group is the new
    -1005798860911 (see _chat_is_allowed).
    """
    chat = update.effective_chat
    if chat is None:
        return False
    user = update.effective_user
    user_id = int(user.id) if user is not None else None
    if getattr(chat, "type", None) == "private":
        return _is_owner(user_id)
    return _chat_is_allowed(chat.id)


async def _player_allowed(update: Update) -> bool:
    """May this user use the player features (games/bank/balance/…)?

    In Saeed's allowed group everyone can, admins included — admins
    use every player feature there besides the bot-settings
    features (Saeed, 2026-12-12). A private chat is OWNER-ONLY:
    admins are locked out of the bot's private chat entirely
    (Saeed, 2026-12-12 ~10:30 Tehran: «ادمین هارو اونجا تو پیوی
    بات قفل کن»), so no private exception for DB admins here.
    Strangers and any other group stay locked out too.
    """
    return _allowed_chat(update)


async def _rate_limited(user_id: int, action: str,
                        seconds: float = 2) -> bool:
    """True if the user already did this action within `seconds`."""
    client = rds.get_redis()
    key = f"rate:{user_id}:{action}"
    return await client.set(
        key, "1", nx=True, px=int(seconds * 1000)) is None


def _callback_rate_seconds(data: str) -> float:
    """Button rate-limit window (Saeed 2026-12-30).

    Only the EXACT same button is locked, for 0.6s — moving
    between buttons/panels is instant (before, the whole button
    family was locked 2s with «یه لحظه صبر کن»). Money buttons
    keep the full 2s so a double-tap can never deduct twice:
    joining a table, closing a table, creating a table by picking
    an amount, and picking the wheel player count."""
    if (data.startswith("table:join:")
            or data.startswith("table:cancel:")
            or data.startswith("wheel:amt:")
            or data.startswith("wheel:count:")
            or (data.startswith("game:") and ":amt:" in data)):
        return 2.0
    return 0.6


def _btn(text: str, callback_data: str, style: str | None = None,
         emoji: str | None = None) -> InlineKeyboardButton:
    """One inline button, with Bot API 9.4 colour + premium icon.

    ``style`` is one of 'primary' (blue), 'success' (green),
    'danger' (red) — the ONLY colours Telegram allows, no hex.
    Saeed asked 2026-12-14 why the glass buttons were not coloured:
    only a few buttons had an explicit style, the rest fell back to
    Telegram's default glass look. So when no style is given, one is
    now inferred — back/cancel/delete/close/ban buttons are 'danger',
    confirm/charge/join-style buttons are 'success', and everything
    else is 'primary' — so every button is coloured. Panels now
    pass explicit styles in a blue/green checkerboard (Saeed
    2026-12-14: «دکمه های پنل یه رنگ نباشن»), red only for
    back/cancel/delete/ban/close. An explicit
    style always wins; style='default' sends NO style at all
    (Telegram's plain glass look). Old Telegram clients (before 2026-02-09)
    ignore style and show the default button — it still works.
    ``emoji`` is a concept name from config.premium_emoji_id
    ('wheel', 'fire', 'crown', 'money', 'swords', 'coin', ...). When
    its custom_emoji_id is configured, Telegram shows that premium
    emoji BEFORE the label; when it is empty (not configured yet),
    the button is sent without an icon and the unicode emoji in
    the label stays as the fallback. Needs PTB >= 22.7 (see
    requirements.txt) and a Premium bot owner (Saeed, 2026-12-11).
    """
    if style is None:
        label = text or ""
        cb = callback_data or ""
        if (cb.endswith(":back") or cb.endswith("_back")
                or any(w in cb for w in (":cancel", ":rm:", ":close",
                                         "cleanlogs", ":ban"))
                or any(w in label for w in ("برگرد", "بازگشت", "لغو",
                                            "حذف", "بستن", "مسدود",
                                            "پاک‌کردن", "رد "))):
            style = "danger"
        elif any(w in label for w in ("تایید", "ارسال به همه",
                                      "شارژ حساب", "پیوستن به میز قمار",
                                      "رفع مسدودیت")):
            style = "success"
        else:
            style = "primary"
    kwargs: dict = {} if style == "default" else {"style": style}
    if emoji is None:
        # Saeed 2026-12-14: buttons whose label emoji stayed plain
        # because the call site passed no emoji= — infer the premium
        # icon from the label itself.
        emoji = concept_for_button(text or "", callback_data or "")
    icon = premium_emoji_id(emoji) if emoji else None
    if icon is not None:
        kwargs["icon_custom_emoji_id"] = icon
        # Saeed 2026-12-14 ~19:45: the plain unicode emoji inside
        # the label showed NEXT TO the premium icon («هنوز
        # معمولین») — with a premium icon attached, strip it so
        # only the premium one renders.
        text = strip_leading_premium_emoji(text)
    return InlineKeyboardButton(text, callback_data=callback_data, **kwargs)


def _copy_btn(text: str, copy_text: str, style: str = "primary",
              emoji: str | None = "copy") -> InlineKeyboardButton:
    """A REAL copy-to-clipboard button (Bot API copy_text).

    Saeed 2026-12-14 (bank-panel screenshot): «درستش کن وقتی این
    کپی رو بزنم بره کلیپ بورد» — the old «کپی شماره واسطه» was a
    callback button that only showed an alert + sent the number as
    a message. copy_text puts the text straight on the clipboard
    in one tap, no callback to the bot. Supported by PTB >= 21.7
    (requirements pin 22.8).
    """
    kwargs: dict = {"style": style,
                    "copy_text": CopyTextButton(text=copy_text)}
    icon = premium_emoji_id(emoji) if emoji else None
    if icon is not None:
        kwargs["icon_custom_emoji_id"] = icon
    return InlineKeyboardButton(text, **kwargs)


def _ents(text: str, code: tuple[str, ...] = (), mentions=None) -> list:
    """Premium-emoji entities for a message text (``[]`` when none
    apply — see app/premium.py). Passed to every reply/send/edit of
    a main screen so its 🎰/🔥/👑/💰/⚔️ show as the premium emoji
    Saeed picked, with the unicode emoji as the fallback. ``code``
    substrings additionally get tap-to-copy code entities.

    The combined list is capped and de-overlapped (Saeed
    2026-12-22: slot stickers turned plain): Telegram rejects an
    edit whose entities overlap wrongly or exceed its entity
    limit, and the old plain-retry then stripped EVERY premium
    sticker from the panel. A premium entity inside a mention /
    code span (e.g. an emoji in a player name) is dropped — the
    mention wins; slot symbols in score lines never overlap a
    name, so they are unaffected. Total cap keeps premium first
    (already ≤50, slot symbols prioritised in premium.py), then
    mentions, then code."""
    mentions_ents = mention_entities(text, mentions)
    code_ents = code_entities(text, code)
    spans = [(e.offset, e.offset + e.length)
             for e in mentions_ents + code_ents]
    premium = [
        e for e in premium_entities(text)
        if not any(e.offset < end and start < e.offset + e.length
                   for start, end in spans)
    ]
    kept = (premium + mentions_ents + code_ents)[:MAX_ENTITIES]
    return sorted(kept, key=lambda e: e.offset)


async def _edit_reply_panel(update, context, panel_message_id, text,
                            keyboard=None) -> None:
    """Show a flow result/error by editing its own panel in place
    (Saeed's rule: nothing opens a separate panel). Only if that
    panel is gone/uneditable fall back to a reply, so a charge or
    confirmation notice is never silently lost."""
    if panel_message_id is not None:
        try:
            await context.bot.edit_message_text(
                chat_id=update.effective_chat.id,
                message_id=int(panel_message_id), text=text,
                reply_markup=keyboard, entities=_ents(text))
            return
        except Exception:
            pass
    await update.message.reply_text(
        text, reply_markup=keyboard, entities=_ents(text))


def _back_keyboard(callback: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[_btn("⬅️ برگرد", callback, style="danger")]])


# --- /start, /help -----------------------------------------------------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _player_allowed(update):
        # Private chat stays owner-only for play; private-table
        # passwords are entered in the GROUP (Saeed 2026-12-18
        # msg 2351: «رمز میز خصوصی هم تو پیوی بات نه، توی گروه
        # بشه» — reverting the audit's PV-only move).
        chat = update.effective_chat
        if chat is not None and getattr(chat, "type", None) == "private" \
                and update.message is not None:
            await _ensure_user(update)
            text = ("🔒 سلام! بازی و رمز میز خصوصی توی گروهه؛ "
                    "اونجا بنویس: قمار یا کازینو")
            await update.message.reply_text(text, entities=_ents(text))
        return
    await _ensure_user(update)
    text = (
        "🪙 سلام! من بات Meowie bot casino هستم.\n\n"
        "برای شروع میز قمار بنویس: قمار یا کازینو\n"
        "«میو کازینو» فقط اسم باته، دستور نیست.\n\n"
        "تو گروه بنویس:\n"
        "🔹 `قمار` یا `کازینو` — باز کردن پنل کازینو و همه بازی‌ها\n"
        "🔹 برای مثال: \u200f`قمار 5000000`، \u200f`قمار 10م`، \u200f`قمار 10m`، \u200f`قمار 10b` — میز دوئل با مبلغ شرط\n"
        "🔹 مبلغ کوتاه، برای مثال: \u200f10م، \u200f10m، \u200f10b\n"
        "🔹 `قمار همه` — میز دوئل با کل حسابت\n"
        "🔹 حداقل مبلغ شرط: 5,000,000 میوپوینت\n"
        "🔹 `موجودی` — دیدن میو پوینت‌هات\n"
        "🔹 برای مثال: \u200f`انتقال میو پوینت 10م`، \u200f`انتقال میو پوینت 10m`، \u200f`انتقال میو پوینت 10b` — انتقال به یه بازیکن دیگه "
        "(روی پیامش ریپلای بزن؛ حداقل 1 سکه، کارمزد 10% از فرستنده)\n"
        "🔹 `لیدربرد` — لیدربرد کازینو\n"
        "🔹 `پروفایل` — آمار شخصی‌ت\n"
        "🔹 `تاریخچه` / `تاریخچه بانک` — تراکنش‌ها و واریز/برداشت\n"
        "🔹 `تیکت پشتیبانی` — مشکلت رو بفرست، ادمین جواب می‌ده\n"
        "🔹 `تاس 5000000` — دوئل تاس 🎲\n"
        "🔹 `بولینگ 5000000` — دوئل بولینگ 🎳\n"
        "🔹 `بسکتبال 5000000` — دوئل بسکتبال 🏀\n"
        "🔹 `دارت 5000000` — دوئل دارت 🎯\n"
        "🔹 `شیر یا خط 5000000 شیر` — دوئل شیر یا خط 🪙\n"
        "🔹 `پنالتی 5000000` — دوئل پنالتی ⚽ (فوتبال هم می‌شه)\n"
        "🔹 `بانک` / `بانک میویی` — شارژ میو پوینت و شماره حساب واسطه\n"
        "🔹 `ثبت تراکنش` — ثبت درخواست بررسی تراکنش\n"
        "\n"
        "سکه‌ها مجازی هستن (میو پوینت)، پول واقعی نیست. 🪙"
    )
    await update.message.reply_text(text, entities=_ents(text))


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await start(update, context)


# --- پنل مدیریت ---------------------------------------------------------------
# Saeed, 2026-12-11 ~21:11 Tehran: an admin panel — set admins, see
# host status, turn the host on/off — plus a log watchdog. The bot
# has no host yet (Saeed puts it on a host himself), so "host
# on/off" is a maintenance-mode toggle here: the bot stops answering
# game/bank commands until an admin turns it back on. True host
# power on/off depends on the host provider and cannot be done
# from inside the bot — see README §10.

def _admin_keyboard(maintenance: bool) -> InlineKeyboardMarkup:
    toggle = "روشن کردن بات" if maintenance else "خاموش کردن بات (تعمیر)"
    return InlineKeyboardMarkup([
        [_btn("🔄 بروزرسانی وضعیت", "admin:refresh", style="success")],
        [_btn("👑 ادمین‌ها", "admin:list", style="primary"),
         _btn("💸 برداشت‌های اخیر", "admin:withdrawals", style="success")],
        [_btn("🏆 برترین‌ها", "admin:top", style="success"),
         _btn("🎲 بازی‌های اخیر", "admin:games", style="primary")],
        [_btn("🔍 جستجوی کاربر", "admin:lookup", style="primary"),
         _btn("📣 پیام همگانی", "admin:bcast", style="success")],
        [_btn("مسدودها", "admin:bans", style="danger"),
         _btn("⚙️ کارمزد برداشت", "admin:fees", style="primary")],
        [_btn("تیکت‌های پشتیبانی", "admin:tickets", style="success"),
         _btn("👋 متن خوش‌آمد", "admin:welcome", style="success")],
        [_btn(toggle, "admin:maint",
              style="success" if maintenance else "danger")],
        [_btn("🗑️ پاک‌کردن لاگ‌ها", "admin:cleanlogs", style="danger")],
        [_btn("⬅️ برگرد", "admin:back")],
    ])


async def _admin_panel_text() -> tuple[str, InlineKeyboardMarkup]:
    stats = await db.admin_stats()
    maintenance = await db.maintenance_on()
    report = logguard.log_dir_report(settings.log_dir)
    mode = "webhook" if settings.webhook_url else "polling"
    text = services.admin_text(stats, maintenance, report, mode, settings.owner_id)
    return text, _admin_keyboard(maintenance)


async def admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/admin (and the «پنل مدیریت» text trigger) — owner + admins only."""
    if not await _admin_allowed(update):
        chat = update.effective_chat
        if chat is not None and getattr(chat, "type", None) == "private":
            await update.message.reply_text("⛔ این پنل فقط برای ادمین‌های باته.", entities=_ents("⛔ این پنل فقط برای ادمین‌های باته."))
        return  # in a group: silent, the bot never talks to strangers
    await _ensure_user(update)
    text, keyboard = await _admin_panel_text()
    await update.message.reply_text(text, reply_markup=keyboard, entities=_ents(text))


async def _admin_add_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Handle a reply to the add-admin prompt with a Telegram user id.

    Same reply-to-panel pattern as the withdraw / change-account
    flows: the prompt message id is stored in Redis, and only a
    reply to that exact message counts. Returns True if handled.
    """
    msg = update.message
    if msg is None or msg.reply_to_message is None or not msg.text:
        return False
    user = update.effective_user
    if user is None:
        return False
    chat_id = update.effective_chat.id
    user_id = int(user.id)
    raw = await rds.get_redis().get(f"admin_add:{chat_id}:{user_id}")
    if not raw:
        return False
    try:
        state = json.loads(raw)
    except ValueError:
        return False
    if state.get("panel_message_id") != msg.reply_to_message.message_id:
        return False
    target = _parse_amount(msg.text.strip())
    panel_id = state.get("panel_message_id")
    if target is None:
        await _edit_reply_panel(update, context, panel_id,
            "❌ آیدی تلگرام باید فقط عدد باشه، مثلاً 123456789\nدوباره در جواب همین پنل بفرست 👇",
            _back_keyboard("admin:list"))
        return True
    if target == settings.owner_id:
        await _edit_reply_panel(update, context, panel_id,
            "👑 این آیدی خود مالکه، همیشه ادمینه و نیازی به اضافه کردن نیست.",
            _back_keyboard("admin:list"))
        return True
    added = await db.add_admin(target, user_id)
    await rds.get_redis().delete(f"admin_add:{chat_id}:{user_id}")
    await _edit_reply_panel(update, context, panel_id,
        f"✅ ادمین اضافه شد: {target}" if added
        else f"کاربر {target} قبلاً ادمین بود.",
        _back_keyboard("admin:list"))
    return True


async def _admin_reply_state(update: Update, key: str) -> dict | None:
    """Load a pending admin reply-prompt state (same pattern as the
    add-admin / withdraw flows). Returns the state dict, or None
    when this message is not a reply to that prompt."""
    msg = update.message
    if msg is None or msg.reply_to_message is None or not msg.text:
        return None
    user = update.effective_user
    if user is None:
        return None
    chat_id = update.effective_chat.id
    raw = await rds.get_redis().get(f"{key}:{chat_id}:{int(user.id)}")
    if not raw:
        return None
    try:
        state = json.loads(raw)
    except ValueError:
        return None
    if state.get("panel_message_id") != msg.reply_to_message.message_id:
        return None
    return state


async def _admin_lookup_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Reply to the user-lookup prompt with a Telegram user id.

    Shows balance, games, entry volume, withdrawals and ban status.
    Returns True if handled."""
    state = await _admin_reply_state(update, "admin_lookup")
    if state is None:
        return False
    if not await _admin_allowed(update):
        return False
    msg = update.message
    target = _parse_amount(msg.text.strip())
    if target is None:
        await _edit_reply_panel(update, context, state.get("panel_message_id"),
            "❌ آیدی تلگرام باید فقط عدد باشه، مثلاً 123456789\nدوباره در جواب همین پنل بفرست 👇",
            _back_keyboard("admin:back"))
        return True
    stats = await db.user_stats(target)
    chat_id = update.effective_chat.id
    user_id = int(update.effective_user.id)
    await rds.get_redis().delete(f"admin_lookup:{chat_id}:{user_id}")
    if stats is None:
        await _edit_reply_panel(update, context, state.get("panel_message_id"),
            f"❌ کاربر {target} پیدا نشد — هنوز بات رو استفاده نکرده.",
            _back_keyboard("admin:back"))
        return True
    _utext = services.admin_user_text(stats)
    await _edit_reply_panel(update, context, state.get("panel_message_id"),
                            _utext, _back_keyboard("admin:back"))
    return True


async def _admin_bcast_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Reply to the broadcast prompt with the message text.

    Nothing is sent yet — the bot shows the text back with a
    confirm button («✅ ارسال به همه») first, so a typo or a wrong
    tap can never spam the whole user list. Returns True if handled.
    """
    state = await _admin_reply_state(update, "admin_bcast")
    if state is None:
        return False
    if not await _admin_allowed(update):
        return False
    msg = update.message
    text = msg.text.strip()
    chat_id = update.effective_chat.id
    user_id = int(update.effective_user.id)
    await rds.get_redis().delete(f"admin_bcast:{chat_id}:{user_id}")
    await rds.get_redis().set(
        f"admin_bcast_draft:{chat_id}:{user_id}",
        json.dumps({"text": text}), ex=600,
    )
    keyboard = InlineKeyboardMarkup([
        [_btn("✅ ارسال به همه", "admin:bcast:send", style="success")],
        [_btn("❌ لغو", "admin:bcast:cancel")],
    ])
    preview = ("📣 پیش‌نمایش پیام همگانی\n"
               "➖➖➖➖➖➖➖➖➖➖\n"
               f"{text}\n"
               "➖➖➖➖➖➖➖➖➖➖\n"
               "مطمئنی؟ بعد از ارسال دیگه نمی‌شه پسش گرفت.")
    await _edit_reply_panel(update, context, state.get("panel_message_id"),
                            preview, keyboard)
    return True


async def _admin_ban_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Reply to the ban prompt: `123456789` or `123456789 دلیل`.

    First token = Telegram user id, the rest (if any) = reason.
    Returns True if handled."""
    state = await _admin_reply_state(update, "admin_ban")
    if state is None:
        return False
    if not await _admin_allowed(update):
        return False
    msg = update.message
    parts = msg.text.strip().split(None, 1)
    target = _parse_amount(parts[0]) if parts else None
    if target is None:
        await _edit_reply_panel(update, context, state.get("panel_message_id"),
            "❌ آیدی تلگرام باید فقط عدد باشه، مثلاً 123456789\nدوباره در جواب همین پنل بفرست 👇",
            _back_keyboard("admin:bans"))
        return True
    reason = parts[1].strip() if len(parts) > 1 else None
    chat_id = update.effective_chat.id
    user_id = int(update.effective_user.id)
    if target == settings.owner_id:
        await _edit_reply_panel(update, context, state.get("panel_message_id"),
            "👑 مالک رو نمی‌شه مسدود کرد.", _back_keyboard("admin:bans"))
        return True
    banned = await db.ban_user(target, user_id, reason)
    await rds.get_redis().delete(f"admin_ban:{chat_id}:{user_id}")
    await _edit_reply_panel(update, context, state.get("panel_message_id"),
        (f"کاربر {target} مسدود شد."
         + (f"\nدلیل: {reason}" if reason else "")) if banned
        else f"کاربر {target} قبلاً مسدود بود.",
        _back_keyboard("admin:bans"))
    return True


async def _admin_ticket_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Reply to the ticket-answer prompt -> answer sent to the user."""
    state = await _admin_reply_state(update, "admin_ticket")
    if state is None:
        return False
    if not await _admin_allowed(update):
        return False
    msg = update.message
    chat_id = update.effective_chat.id
    user_id = int(update.effective_user.id)
    await rds.get_redis().delete(f"admin_ticket:{chat_id}:{user_id}")
    ticket = await db.answer_ticket(int(state["ticket_id"]), user_id, msg.text.strip())
    if ticket is None:
        await _edit_reply_panel(update, context, state.get("panel_message_id"),
            "این تیکت قبلاً جواب داده یا بسته شده.",
            _back_keyboard("admin:tickets"))
        return True
    try:
        await context.bot.send_message(
            chat_id=int(ticket["user_id"]),
            text=f"جواب تیکت پشتیبانی #{ticket['id']} 🪙\n"
                 "➖➖➖➖➖➖➖➖➖➖\n" + msg.text.strip(), entities=_ents(f"جواب تیکت پشتیبانی #{ticket['id']} 🪙\n"
                 "➖➖➖➖➖➖➖➖➖➖\n" + msg.text.strip()))
    except Exception:
        pass
    await _edit_reply_panel(update, context, state.get("panel_message_id"),
        f"✅ جواب تیکت #{ticket['id']} برای کاربر فرستاده شد.",
        _back_keyboard("admin:tickets"))
    return True


async def _admin_list_keyboard(admins: list[dict],
                               is_owner: bool = False) -> InlineKeyboardMarkup:
    # Add/remove admin stays open to admins (Saeed 2026-12-18:
    # «اضافه کردن ادمین بمونه» — reverted from the final audit).
    rows = [[_btn("➕ اضافه کردن ادمین", "admin:add", style="success")]]
    for a in admins:
        rows.append([_btn(f"🗑️ حذف {a['telegram_id']}",
                          f"admin:rm:{a['telegram_id']}", style="danger")])
    rows.append([_btn("⬅️ برگرد", "admin:back")])
    return InlineKeyboardMarkup(rows)


def _withdrawals_keyboard(rows: list[dict],
                          is_owner: bool = False) -> InlineKeyboardMarkup:
    """One ✅ / ❌ pair per PENDING withdrawal (reviewed ones get no
    buttons — their state is already final). Buttons carry the
    sequential withdrawal number (#N from withdraw_no_seq) so an
    admin can tell two same-amount requests apart."""
    keyboard_rows = []
    for r in rows:
        # Approve/reject is owner-only (final audit 2026-12-18):
        # non-owner admins see the list, never the buttons.
        if is_owner and not r.get("review_status"):
            amount = fmt(-int(r["amount"]))
            no = r.get("withdraw_no")
            label = f"#{no} · {amount}" if no is not None else amount
            keyboard_rows.append([
                _btn(f"✅ تایید {label}", f"admin:wd:ok:{r['id']}", style="success"),
                _btn(f"❌ رد {label}", f"admin:wd:no:{r['id']}", style="danger"),
            ])
    keyboard_rows.append([_btn("⬅️ برگرد", "admin:back")])
    return InlineKeyboardMarkup(keyboard_rows)


async def _show_withdrawals(query, user_id: int | None = None) -> None:
    rows = await db.recent_withdrawals()
    fee = await db.get_withdraw_fee()
    text = services.admin_withdrawals_text(rows, fee)
    await query.edit_message_text(
        text, reply_markup=_withdrawals_keyboard(
            rows, is_owner=_is_owner(user_id)), entities=_ents(text))


async def _show_fee_settings(query) -> None:
    """«⚙️ کارمزد برداشت» screen — current fee and the button to
    set it (reply-to-prompt, same pattern as add-admin / ban)."""
    fee = await db.get_withdraw_fee()
    text = services.admin_fee_text(fee)
    keyboard = InlineKeyboardMarkup([
        [_btn("✏️ تنظیم کارمزد برداشت", "admin:fee:set", style="success")],
        [_btn("⬅️ برگرد", "admin:back")],
    ])
    await query.edit_message_text(
        text, reply_markup=keyboard, entities=_ents(text))


async def _admin_fee_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Reply to the withdrawal-fee prompt with the value.

    Accepted: a fixed amount in میو پوینت (e.g. "50000", shorthand
    "250k"/"10m"/"1b" via _parse_coin_amount, Saeed 2026-12-22)
    or a percent (e.g. "1%") — stored normalised. (The fee itself
    is fixed at 250,000 in rules.withdraw_fee_amount; this form
    only records the value.) Replying «حذف» clears it.
    Returns True if handled."""
    msg = update.message
    if msg is None or msg.reply_to_message is None or not msg.text:
        return False
    user = update.effective_user
    if user is None:
        return False
    chat_id = update.effective_chat.id
    user_id = int(user.id)
    raw = await rds.get_redis().get(f"admin_set_fee:{chat_id}:{user_id}")
    if not raw:
        return False
    try:
        state = json.loads(raw)
    except ValueError:
        return False
    if state.get("panel_message_id") != msg.reply_to_message.message_id:
        return False
    if not await _admin_allowed(update):
        return False
    text = msg.text.strip()
    await rds.get_redis().delete(f"admin_set_fee:{chat_id}:{user_id}")
    if text in ("حذف", "پاک", "حذف کن"):
        await db.set_withdraw_fee(None)
        await _edit_reply_panel(update, context, state.get("panel_message_id"),
            "💸 کارمزد برداشت ثابته: 250,000 میوپوینت",
            _back_keyboard("admin:fees"))
        return True
    pct = re.fullmatch(r"(\d+)%", _norm_digits(text).replace(" ", ""))
    amount = None if pct else _parse_coin_amount(text)
    if pct is None and amount is None:
        await _edit_reply_panel(update, context, state.get("panel_message_id"),
            "❌ مقدار باید مبلغ ثابت باشه (برای مثال: \u200f50000، \u200f250k، \u200f10م، \u200f10m، \u200f10b) "
            "یا درصد (برای مثال: 1%).\n"
            "برای پاک کردن، «حذف» بفرست.", _back_keyboard("admin:fees"))
        return True
    await db.set_withdraw_fee(f"{pct.group(1)}%" if pct else str(amount))
    await _edit_reply_panel(update, context, state.get("panel_message_id"),
        "✅ کارمزد برداشت ثابته: 250,000 میوپوینت",
        _back_keyboard("admin:fees"))
    return True


DEFAULT_WELCOME_TEXT = (
    "👋 خوش اومدی {name} به کازینو ساواکی 👑\n"
    "برای شروع بنویس: قمار یا کازینو\n"
    "موجودی، بانک و قوانین هم توی پنل هستن.\n"
    "قبل از قمار و استفاده از بات، حتماً بات رو استارت کنید 🙏\n"
    "موفق باشی 🪙")


async def _show_welcome_settings(query) -> None:
    """«👋 متن خوش‌آمد» screen — current welcome text + set/clear."""
    current = await db.get_setting("welcome_text")
    shown = DEFAULT_WELCOME_TEXT if current is None else (
        current or "— خاموشه، خوش‌آمدی فرستاده نمی‌شه —")
    text = ("👋 متن خوش‌آمد عضو جدید\n"
            "➖➖➖➖➖➖➖➖➖➖\n"
            f"{shown}\n"
            "➖➖➖➖➖➖➖➖➖➖\n"
            "🔹 {name} توی متن با اسم عضو جدید جایگزین می‌شه.")
    keyboard = InlineKeyboardMarkup([
        [_btn("✏️ تنظیم متن خوش‌آمد", "admin:welcome:set", style="success")],
        [_btn("🗑️ خاموش کردن خوش‌آمد", "admin:welcome:off", style="danger")],
        [_btn("⬅️ برگرد", "admin:back")],
    ])
    await query.edit_message_text(
        text, reply_markup=keyboard, entities=_ents(text))


async def _admin_welcome_reply(update: Update,
                               context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Reply to the welcome-text prompt with the new text.

    Stored in bot_settings (welcome_text) so it survives restarts.
    «حذف» turns the welcome off. Returns True if handled."""
    msg = update.message
    if msg is None or msg.reply_to_message is None or not msg.text:
        return False
    user = update.effective_user
    if user is None:
        return False
    chat_id = update.effective_chat.id
    user_id = int(user.id)
    raw = await rds.get_redis().get(f"admin_set_welcome:{chat_id}:{user_id}")
    if not raw:
        return False
    try:
        state = json.loads(raw)
    except ValueError:
        return False
    if state.get("panel_message_id") != msg.reply_to_message.message_id:
        return False
    if not await _admin_allowed(update):
        return False
    text = msg.text.strip()
    await rds.get_redis().delete(f"admin_set_welcome:{chat_id}:{user_id}")
    if text in ("حذف", "پاک", "حذف کن", "خاموش"):
        await db.set_setting("welcome_text", "")
        reply = "🗑️ خوش‌آمد خاموش شد؛ برای عضو جدید پیامی فرستاده نمی‌شه."
        await _edit_reply_panel(update, context, state.get("panel_message_id"),
                                reply, _back_keyboard("admin:welcome"))
        return True
    await db.set_setting("welcome_text", text)
    reply = f"✅ متن خوش‌آمد تنظیم شد:\n{text}"
    await _edit_reply_panel(update, context, state.get("panel_message_id"),
                            reply, _back_keyboard("admin:welcome"))
    return True


async def _send_welcome(context, chat_id, member) -> None:
    """Send the welcome text once per join (Saeed, 2026-12-15).

    Both join signals funnel here — the new_chat_members service
    message AND the chat_member update (joining via invite/public
    link does not always produce a service message, which is why a
    join went unwelcomed) — so a Redis NX guard stops a double
    welcome when both fire. Text from the admin panel
    (bot_settings welcome_text); unset = DEFAULT_WELCOME_TEXT,
    empty = off. {name} = the new member's first name."""
    if member is None or getattr(member, "is_bot", False):
        return
    try:
        fresh = await rds.get_redis().set(
            f"welcomed:{chat_id}:{member.id}", "1", nx=True, ex=120)
    except Exception:
        fresh = True  # Redis down: welcome anyway, never stay silent
    if not fresh:
        return
    current = await db.get_setting("welcome_text")
    template = DEFAULT_WELCOME_TEXT if current is None else current
    if not template:
        return
    text = template.replace("{name}", member.first_name or "رفیق")
    try:
        await context.bot.send_message(
            chat_id=chat_id, text=text,
            entities=_ents(text, mentions=[
                (member.first_name or "رفیق", member.id)]))
    except Exception:
        # Premium entities must never swallow the welcome itself.
        try:
            await context.bot.send_message(
                chat_id=chat_id, text=text, entities=None)
        except Exception:
            log.exception("welcome send failed chat=%s user=%s",
                          chat_id, member.id)


async def on_new_members(update: Update,
                         context: ContextTypes.DEFAULT_TYPE) -> None:
    """Welcome via the new_chat_members service message."""
    msg = update.effective_message
    if msg is None or not msg.new_chat_members:
        return
    chat = update.effective_chat
    if chat is None or getattr(chat, "type", None) == "private":
        return
    if not _chat_is_allowed(chat.id):
        return
    for member in msg.new_chat_members:
        await _send_welcome(context, chat.id, member)


async def on_chat_member(update: Update,
                         context: ContextTypes.DEFAULT_TYPE) -> None:
    """Welcome via chat_member updates (Saeed, 2026-12-15).

    Joining through an invite/public link may not create a
    new_chat_members service message; Telegram still sends a
    chat_member update to admin bots, so this is the reliable
    join signal. Only a real not-member -> member transition
    counts (promotions/restrictions of existing members don't)."""
    cmu = update.chat_member
    if cmu is None:
        return
    chat = cmu.chat
    if chat is None or getattr(chat, "type", None) == "private":
        return
    if not _chat_is_allowed(chat.id):
        return

    def _is_member(cm) -> bool:
        if cm is None:
            return False
        if cm.status in ("member", "administrator", "creator"):
            return True
        return cm.status == "restricted" and bool(
            getattr(cm, "is_member", False))

    if _is_member(cmu.old_chat_member) or not _is_member(
            cmu.new_chat_member):
        return
    await _send_welcome(context, chat.id, cmu.new_chat_member.user)


async def _show_bans(query) -> None:
    rows = await db.list_banned()
    text = services.admin_bans_text(rows)
    keyboard_rows = [[_btn("➕ مسدود کردن", "admin:ban", style="danger")]]
    for r in rows:
        keyboard_rows.append([_btn(f"✅ رفع مسدودیت {r['telegram_id']}",
                                   f"admin:unban:{r['telegram_id']}",
                                   style="success")])
    keyboard_rows.append([_btn("⬅️ برگرد", "admin:back")])
    await query.edit_message_text(
        text, reply_markup=InlineKeyboardMarkup(keyboard_rows),
        entities=_ents(text))


async def _on_admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE,
                             query, data: str) -> None:
    """Admin-panel button presses. Caller already checked _admin_allowed."""
    """Admin-panel button presses. Caller already checked _admin_allowed."""
    chat_id = update.effective_chat.id
    user_id = int(update.effective_user.id)

    async def _show_panel() -> None:
        text, keyboard = await _admin_panel_text()
        await query.edit_message_text(
            text, reply_markup=keyboard, entities=_ents(text))

    if data.startswith("admin:dep:"):
        # Manual deposit approval (Saeed, 2026-12-15): player typed
        # «ثبت تراکنش <مبلغ>» because the Meowie guide panel text is
        # what reaches the bot, not the receipt. Owner approves in PV.
        # Manual deposit approval is OWNER-only, even though the
        # button is only ever sent to his PV (defence in depth:
        # other admins approve withdrawals, never mint deposits).
        if not _is_owner(user_id):
            await query.answer("⛔ فقط مالک می‌تونه واریز رو تایید کنه.",
                               show_alert=True)
            return
        parts = data.split(":")
        if len(parts) < 6 or parts[2] not in ("ok", "no") \
                or not parts[3].isdigit() or not parts[4].isdigit() \
                or int(parts[4]) < settings.min_entry or not parts[5]:
            await query.answer("❌ درخواست نامعتبر", show_alert=True)
            return
        action, target_id, dep_amount = parts[2], int(parts[3]), int(parts[4])
        key = parts[5]
        done = await rds.get_redis().set(
            f"dep_done:{key}", "1", nx=True, ex=86400)
        if not done:
            await query.answer("قبلاً بررسی شده.", show_alert=True)
            return
        if action == "ok":
            new_bal = await db.credit(target_id, dep_amount, "deposit")
            text = (f"✅ واریز {fmt(dep_amount)} تایید و شارژ شد.\n"
                    f"موجودی جدید بازیکن: {fmt(new_bal)}")
        else:
            text = f"❌ واریز {fmt(dep_amount)} رد شد."
        await query.answer()
        await query.edit_message_text(text, entities=_ents(text))
        # Notify the player, and ONLY the group the request came
        # from (Saeed 2026-12-30) — never every allowed group.
        # Old buttons without an origin chat notify the player only.
        _origin = None
        if len(parts) > 6:
            try:
                _origin = int(parts[6])
            except ValueError:
                _origin = None
        _targets = (target_id, _origin) if _origin else (target_id,)
        for _chat in _targets:
            try:
                await context.bot.send_message(
                    chat_id=_chat, text=text, entities=_ents(text))
            except Exception:
                pass
        return

    if data in ("admin:refresh", "admin:back"):
        await query.answer()
        await _show_panel()
        return

    if data == "admin:welcome":
        await _show_welcome_settings(query)
        await query.answer()
        return

    if data == "admin:welcome:off":
        await db.set_setting("welcome_text", "")
        await query.answer("🗑️ خوش‌آمد خاموش شد.")
        await _show_welcome_settings(query)
        return

    if data == "admin:welcome:set":
        await query.answer()
        prompt = ("👋 تنظیم متن خوش‌آمد\n\n"
                  "متن جدید رو در جواب همین پیام بفرست.\n"
                  "{name} با اسم عضو جدید جایگزین می‌شه.\n"
                  "برای خاموش کردن، «حذف» بفرست.")
        await query.edit_message_text(text=prompt, reply_markup=_back_keyboard("admin:welcome"), entities=_ents(prompt))
        await rds.get_redis().set(
            f"admin_set_welcome:{chat_id}:{user_id}",
            json.dumps({"panel_message_id": query.message.message_id}),
            ex=settings.table_ttl_seconds,
        )
        return

    if data == "admin:list":
        admins = await db.list_admins()
        text = services.admin_list_text(admins, settings.owner_id)
        await query.edit_message_text(
            text, reply_markup=await _admin_list_keyboard(admins, is_owner=_is_owner(user_id)),
            entities=_ents(text))
        await query.answer()
        return

    if data == "admin:add":
        await query.answer()
        await query.edit_message_text(text="👑 اضافه کردن ادمین\n\n"
                 "آیدی عددی تلگرام ادمین جدید رو در جواب همین پیام بفرست.\n"
                 "مثلاً 123456789",
        reply_markup=_back_keyboard("admin:list"), entities=_ents("👑 اضافه کردن ادمین\n\n"
                 "آیدی عددی تلگرام ادمین جدید رو در جواب همین پیام بفرست.\n"
                 "مثلاً 123456789"))
        await rds.get_redis().set(
            f"admin_add:{chat_id}:{user_id}",
            json.dumps({"panel_message_id": query.message.message_id}),
            ex=settings.table_ttl_seconds,
        )
        return

    if data == "admin:withdrawals":
        await _show_withdrawals(query, user_id)
        await query.answer()
        return

    if data == "admin:fees":
        await _show_fee_settings(query)
        await query.answer()
        return

    if data == "admin:fee:set":
        # Prompt for the value (reply-to-message, same pattern as
        # add-admin / ban). The value is a raw string — fixed amount
        # (e.g. "50000") or percent (e.g. "1%") — stored as-is.
        await query.answer()
        await query.edit_message_text(text="💸 تنظیم کارمزد برداشت\n\n"
                 "مقدار رو در جواب همین پیام بفرست — مبلغ ثابت\n"
                 "(برای مثال: \u200f50000، \u200f250k، \u200f10م، \u200f10m، \u200f10b) یا درصد (برای مثال: 1%).\n"
                 "برای پاک کردن، «حذف» بفرست.",
        reply_markup=_back_keyboard("admin:fees"), entities=_ents("💸 تنظیم کارمزد برداشت\n\n"
                 "مقدار رو در جواب همین پیام بفرست — مبلغ ثابت\n"
                 "(برای مثال: \u200f50000، \u200f250k، \u200f10م، \u200f10m، \u200f10b) یا درصد (برای مثال: 1%).\n"
                 "برای پاک کردن، «حذف» بفرست."))
        await rds.get_redis().set(
            f"admin_set_fee:{chat_id}:{user_id}",
            json.dumps({"panel_message_id": query.message.message_id}),
            ex=settings.table_ttl_seconds,
        )
        return

    if data.startswith("admin:wd:"):
        if not _is_owner(user_id):
            await query.answer(
                "⛔ فقط مالک می‌تونه برداشت رو تایید/رد کنه.",
                show_alert=True)
            return
        # ✅ approve / ❌ reject one withdrawal. The status flip is
        # atomic in db.review_withdrawal — a second tap (or a second
        # admin) gets None back and changes nothing, so a reject can
        # never refund twice.
        parts = data.split(":")
        approve = parts[2] == "ok"
        tx_id = _parse_amount(parts[3]) if len(parts) > 3 else None
        if tx_id is None:
            await query.answer("❌ برداشت نامعتبر", show_alert=True)
            return
        reviewed = await db.review_withdrawal(tx_id, user_id, approve)
        if reviewed is None:
            await query.answer("این برداشت قبلاً بررسی شده.")
        elif approve:
            await query.answer(f"✅ برداشت {fmt(-int(reviewed['amount']))} تایید شد.")
        else:
            await query.answer(
                f"❌ برداشت رد شد — {fmt(-int(reviewed['amount']))} به موجودی برگشت.")
        await _show_withdrawals(query, user_id)
        return

    if data == "admin:top":
        rows = await db.top_players()
        text = services.admin_top_text(rows)
        keyboard = InlineKeyboardMarkup([
            [_btn("⬅️ برگرد", "admin:back")],
        ])
        await query.edit_message_text(text, reply_markup=keyboard, entities=_ents(text))
        await query.answer()
        return

    if data == "admin:games":
        rows = await db.recent_games()
        text = services.admin_games_text(rows)
        keyboard = InlineKeyboardMarkup([
            [_btn("⬅️ برگرد", "admin:back")],
        ])
        await query.edit_message_text(text, reply_markup=keyboard, entities=_ents(text))
        await query.answer()
        return

    if data == "admin:lookup":
        await query.answer()
        await query.edit_message_text(text="🔍 جستجوی کاربر\n\n"
                 "آیدی عددی تلگرام کاربر رو در جواب همین پیام بفرست.\n"
                 "مثلاً 123456789",
        reply_markup=_back_keyboard("admin:back"), entities=_ents("🔍 جستجوی کاربر\n\n"
                 "آیدی عددی تلگرام کاربر رو در جواب همین پیام بفرست.\n"
                 "مثلاً 123456789"))
        await rds.get_redis().set(
            f"admin_lookup:{chat_id}:{user_id}",
            json.dumps({"panel_message_id": query.message.message_id}),
            ex=settings.table_ttl_seconds,
        )
        return

    if data == "admin:bcast":
        await query.answer()
        await query.edit_message_text(text="📣 پیام همگانی\n\n"
                 "متن پیام رو در جواب همین پیام بفرست.\n"
                 "قبل از ارسال، پیش‌نمایش رو با دکمه تایید نشونت می‌دم.",
        reply_markup=_back_keyboard("admin:back"), entities=_ents("📣 پیام همگانی\n\n"
                 "متن پیام رو در جواب همین پیام بفرست.\n"
                 "قبل از ارسال، پیش‌نمایش رو با دکمه تایید نشونت می‌دم."))
        await rds.get_redis().set(
            f"admin_bcast:{chat_id}:{user_id}",
            json.dumps({"panel_message_id": query.message.message_id}),
            ex=settings.table_ttl_seconds,
        )
        return

    if data == "admin:bcast:send":
        raw = await rds.get_redis().get(f"admin_bcast_draft:{chat_id}:{user_id}")
        if not raw:
            await query.answer("❌ متن پیام پیدا نشد، دوباره بفرست.", show_alert=True)
            return
        try:
            draft = json.loads(raw)
        except ValueError:
            draft = {}
        text = (draft.get("text") or "").strip()
        if not text:
            await query.answer("❌ متن پیام خالیه.", show_alert=True)
            return
        await rds.get_redis().delete(f"admin_bcast_draft:{chat_id}:{user_id}")
        await query.answer("📣 در حال ارسال به همه...")
        user_ids = await db.all_user_ids()
        sent = failed = skipped = 0
        for i, uid in enumerate(user_ids):
            if await db.is_banned(uid):
                skipped += 1
                continue
            try:
                await context.bot.send_message(chat_id=uid, text=text, entities=_ents(text))
                sent += 1
            except Exception:
                failed += 1
            if (i + 1) % 20 == 0:
                await asyncio.sleep(0.1)
        report = (
            "📣 پیام همگانی ارسال شد\n"
            "➖➖➖➖➖➖➖➖➖➖\n"
            f"✅ رسیده: {sent}\n"
            f"❌ نرسیده: {failed}\n"
            f"مسدود (رد شد): {skipped}"
        )
        keyboard = InlineKeyboardMarkup([
            [_btn("⬅️ برگرد", "admin:back")],
        ])
        await query.edit_message_text(
            report, reply_markup=keyboard, entities=_ents(report))
        return

    if data == "admin:bcast:cancel":
        await rds.get_redis().delete(f"admin_bcast_draft:{chat_id}:{user_id}")
        await query.answer("لغو شد.")
        await _show_panel()
        return

    if data == "admin:bans":
        await _show_bans(query)
        await query.answer()
        return

    if data == "admin:ban":
        await query.answer()
        await query.edit_message_text(text="مسدود کردن کاربر\n\n"
                 "آیدی عددی تلگرام کاربر رو در جواب همین پیام بفرست.\n"
                 "می‌تونی دلیل رو هم بعدش بنویسی، مثلاً:\n"
                 "123456789 تقلب",
        reply_markup=_back_keyboard("admin:bans"), entities=_ents("مسدود کردن کاربر\n\n"
                 "آیدی عددی تلگرام کاربر رو در جواب همین پیام بفرست.\n"
                 "می‌تونی دلیل رو هم بعدش بنویسی، مثلاً:\n"
                 "123456789 تقلب"))
        await rds.get_redis().set(
            f"admin_ban:{chat_id}:{user_id}",
            json.dumps({"panel_message_id": query.message.message_id}),
            ex=settings.table_ttl_seconds,
        )
        return

    if data.startswith("admin:unban:"):
        target = _parse_amount(data.split(":")[-1])
        if target is None:
            await query.answer("❌ آیدی نامعتبر", show_alert=True)
            return
        unbanned = await db.unban_user(target)
        await query.answer(
            f"✅ مسدودیت {target} برداشته شد." if unbanned else "این کاربر مسدود نبود.")
        await _show_bans(query)
        return

    if data == "admin:tickets":
        rows = await db.open_tickets()
        text = services.tickets_text(rows)
        kb = [[_btn(f"جواب #{r['id']}", f"admin:ticket:answer:{r['id']}", style="success"),
               _btn(f"بستن #{r['id']}", f"admin:ticket:close:{r['id']}",
                    style="danger")] for r in rows]
        kb.append([_btn("⬅️ برگرد", "admin:back")])
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb),
                                      entities=_ents(text))
        await query.answer()
        return

    if data.startswith("admin:ticket:answer:"):
        ticket_id = _parse_amount(data.split(":")[-1])
        await query.answer()
        await query.edit_message_text(text=f"جواب تیکت #{ticket_id}\n\nجوابت رو در جواب همین پیام بفرست؛"
                 " مستقیم برای کاربر ارسال می‌شه.", reply_markup=_back_keyboard("admin:tickets"), entities=_ents(f"جواب تیکت #{ticket_id}\n\nجوابت رو در جواب همین پیام بفرست؛"
                 " مستقیم برای کاربر ارسال می‌شه."))
        await rds.get_redis().set(
            f"admin_ticket:{chat_id}:{user_id}",
            json.dumps({"panel_message_id": query.message.message_id, "ticket_id": ticket_id}),
            ex=settings.table_ttl_seconds)
        return

    if data.startswith("admin:ticket:close:"):
        ticket_id = _parse_amount(data.split(":")[-1])
        ticket = await db.close_ticket(ticket_id, user_id) if ticket_id else None
        await query.answer("تیکت بسته شد." if ticket else "این تیکت قبلاً بسته شده.")
        if ticket:
            try:
                await context.bot.send_message(
                    chat_id=int(ticket["user_id"]),
                    text=f"تیکت پشتیبانی #{ticket['id']} بسته شد.", entities=_ents(f"تیکت پشتیبانی #{ticket['id']} بسته شد."))
            except Exception:
                pass
        rows = await db.open_tickets()
        text = services.tickets_text(rows)
        kb = [[_btn(f"جواب #{r['id']}", f"admin:ticket:answer:{r['id']}", style="success"),
               _btn(f"بستن #{r['id']}", f"admin:ticket:close:{r['id']}",
                    style="danger")] for r in rows]
        kb.append([_btn("⬅️ برگرد", "admin:back")])
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb),
                                      entities=_ents(text))
        return

    if data == "admin:maint":
        current = await db.maintenance_on()
        await db.set_maintenance(not current)
        await query.answer(
            "بات خاموش شد (حالت تعمیر)" if not current else "بات روشن شد")
        await _show_panel()
        return

    if data == "admin:cleanlogs":
        report = logguard.cleanup_logs(
            settings.log_dir, settings.log_retention_days, settings.log_max_total_mb)
        text = (
            "🗑️ پاک‌کردن لاگ‌ها\n"
            "➖➖➖➖➖➖➖➖➖➖\n"
            f"🗑️ فایل‌های حذف‌شده: {report['removed']}\n"
            f"📦 فضای آزادشده: {logguard.format_bytes(report['freed_bytes'])}\n"
            f"🗂 باقی‌مانده: {report['files_left']} فایل، "
            f"{logguard.format_bytes(report['bytes_left'])}"
        )
        keyboard = InlineKeyboardMarkup([
            [_btn("⬅️ برگرد", "admin:back")],
        ])
        await query.edit_message_text(text, reply_markup=keyboard, entities=_ents(text))
        await query.answer()
        return

    if data.startswith("admin:rm:"):
        target = _parse_amount(data.split(":")[-1])
        if target is None:
            await query.answer("❌ آیدی نامعتبر", show_alert=True)
            return
        if target == settings.owner_id:
            await query.answer("👑 مالک رو نمی‌شه حذف کرد.", show_alert=True)
            return
        removed = await db.remove_admin(target)
        await query.answer(
            f"✅ ادمین {target} حذف شد." if removed else "این کاربر ادمین نبود.")
        admins = await db.list_admins()
        text = services.admin_list_text(admins, settings.owner_id)
        await query.edit_message_text(
            text, reply_markup=await _admin_list_keyboard(admins, is_owner=_is_owner(user_id)),
            entities=_ents(text))
        return

    await query.answer()


# --- لیدربرد -----------------------------------------------------------------
# Saeed, 2026-12-11 ~23:41 Tehran: the reference bot's leaderboard
# panel (screenshot: «🏆 لیدربرد کازینو — کدوم لیدربرد رو می‌خوای
# ببینی میوخل؟» with 4 categories). Trigger is the BARE word
# «لیدربرد» — he first said «لیدربرد میویی», then corrected it to
# bare «لیدربرد» at ~23:47 Tehran. Visible to group members +
# admins + owner: NOT public outside Saeed's group, NOT admin-only.
# Banned users are refused; maintenance mode blocks non-admins like
# the other game commands.

def _leaderboard_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn("🏆 شکارچی‌های برد", "lb:wins", style="success", emoji="trophy"),
         _btn("🎰 پرقمارترین‌ها", "lb:games", style="primary", emoji="wheel")],
        [_btn("🪙 میولدارها", "lb:rich", style="primary", emoji="coin"),
         _btn("💰 دل‌گنده‌ها", "lb:whales", style="success", emoji="money")],
    ])


async def _leaderboard_allowed(update: Update) -> bool:
    """May this user see the leaderboard here?

    Private chat: owner only (admins are locked out of the bot's
    private chat entirely — Saeed, 2026-12-12 ~10:30 Tehran).
    Group: only Saeed's own group (ALLOWED_CHAT_ID); any member
    there can see it — it is NOT admin-only. Anywhere else: silent.
    """
    chat = update.effective_chat
    user = update.effective_user
    if chat is None or user is None:
        return False
    if getattr(chat, "type", None) == "private":
        return await _admin_allowed(update)
    return _chat_is_allowed(chat.id)


async def leaderboard_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«لیدربرد» — the leaderboard panel (group members + admins + owner)."""
    if not await _leaderboard_allowed(update):
        chat = update.effective_chat
        if chat is not None and getattr(chat, "type", None) == "private":
            await update.message.reply_text("⛔ لیدربرد فقط برای اعضای گروه و ادمین‌های باته.", entities=_ents("⛔ لیدربرد فقط برای اعضای گروه و ادمین‌های باته."))
        return  # in a group: silent, the bot never talks to strangers
    if await db.is_banned(int(update.effective_user.id)):
        await update.message.reply_text(BANNED_TEXT, entities=_ents(BANNED_TEXT))
        return
    if await _maintenance_blocked(update):
        await update.message.reply_text(MAINTENANCE_TEXT, entities=_ents(MAINTENANCE_TEXT))
        return
    await _ensure_user(update)
    await update.message.reply_text(
        services.LEADERBOARD_TEXT, reply_markup=_leaderboard_keyboard(),
        entities=_ents(services.LEADERBOARD_TEXT),
    )


async def _on_leaderboard_callback(update: Update, context: ContextTypes.DEFAULT_TYPE,
                                   query, data: str) -> None:
    """Leaderboard category buttons. Caller already checked the
    leaderboard gate; banned / maintenance are checked in on_callback
    before this is reached."""
    back = InlineKeyboardMarkup([
        [_btn("⬅️ برگرد به لیدربرد", "lb:panel")],
    ])
    if data == "lb:panel":
        await query.edit_message_text(
            services.LEADERBOARD_TEXT, reply_markup=_leaderboard_keyboard(),
            entities=_ents(services.LEADERBOARD_TEXT),
        )
        await query.answer()
        return
    # Saeed, 2026-12-17 (msg 2067): bottom line is the viewer's own
    # «رتبه شما : N (مقدار)», like the reference screenshot.
    viewer = int(query.from_user.id)
    if data == "lb:wins":
        rows = await db.leaderboard_winners(limit=5)
        text = services.leaderboard_winners_text(
            rows, me=await db.leaderboard_rank("wins", viewer))
    elif data == "lb:games":
        rows = await db.leaderboard_games(limit=5)
        text = services.leaderboard_games_text(
            rows, me=await db.leaderboard_rank("games", viewer))
    elif data == "lb:rich":
        rows = await db.top_players(limit=5)
        text = services.leaderboard_rich_text(
            rows, me=await db.leaderboard_rank("rich", viewer))
    elif data == "lb:whales":
        rows = await db.leaderboard_whales(limit=5)
        text = services.leaderboard_whales_text(
            rows, me=await db.leaderboard_rank("whales", viewer))
    else:
        await query.answer()
        return
    await query.edit_message_text(text, reply_markup=back, entities=_ents(text))
    await query.answer()


# --- پروفایل / تاریخچه / تیکت / بازی‌های دوئلی ------------------------------
# Saeed, 2026-12-12 ~09:31 Tehran: profile + personal stats, bank
# deposit/withdrawal history, support tickets, and mini-game duels
# built like the wheel casino: same min entry, join button, 90/10
# payout, tie refund. Coin flip removed ~09:39, then restored
# ~09:42 («شیر یا خط رو باز اضافه کن») together with bowling 🎳,
# basketball 🏀 and dart 🎯. Dice-like games use Telegram's own
# dice emoji (value = score, higher wins); coin flip is flipped by
# the bot with secrets once the table fills (creator picks شیر/خط,
# joiner gets the other side — no tie possible).

# game -> (command word, example, how-to line)
MINI_GAMES = {
    "dice": ("تاس", "تاس 5000000",
             "هر بازیکن یک بار 🎲 می‌اندازد؛ تاس بزرگ‌تر برنده است، "
             "مساوی یعنی برگشت مبلغ شرط."),
    "bowling": ("بولینگ", "بولینگ 5000000",
                "هر بازیکن یک بار 🎳 می‌اندازد؛ امتیاز بزرگ‌تر برنده است، "
                "مساوی یعنی برگشت مبلغ شرط."),
    "basketball": ("بسکتبال", "بسکتبال 5000000",
                   "هر بازیکن یک بار 🏀 می‌اندازد؛ امتیاز بزرگ‌تر برنده است، "
                   "مساوی یعنی برگشت مبلغ شرط."),
    "dart": ("دارت", "دارت 5000000",
             "هر بازیکن یک بار 🎯 می‌اندازد؛ امتیاز بزرگ‌تر برنده است، "
             "مساوی یعنی برگشت مبلغ شرط."),
    # شیر یا خط restored as a reachable game (2026-12-14): menu
    # button + «شیر یا خط <مبلغ> شیر/خط» command. The bot flips with
    # secrets once the table fills; creator picks a side, the joiner
    # gets the other — no tie possible.
    "coin": ("شیر یا خط", "شیر یا خط 5000000 شیر",
             "سازنده شیر یا خط رو انتخاب می‌کنه، حریف طرف مقابل رو "
             "می‌گیره؛ بات سکه رو می‌چرخونه و برنده 90% پات رو می‌گیره."),
    # پنالتی (Saeed 2026-12-30): two players, each throws ⚽ once,
    # higher Telegram dice value wins, tie refunds — exactly like
    # dart. «پنالتی <مبلغ>» and «فوتبال <مبلغ>» both work.
    "penalty": ("پنالتی", "پنالتی 5000000",
                "هر بازیکن یک بار ⚽ می‌اندازد؛ امتیاز بزرگ‌تر برنده است، "
                "مساوی یعنی برگشت مبلغ شرط."),
}

def _amount_presets() -> list[int]:
    """Glass-button bet amounts (Saeed, 2026-12-14 ~21:00 Tehran:
    «چرا هنوز میز رو میخاد تو پنل جدا باز کنه ... اگه چنتا دکمه
    شیشه ای اینجا اضافه کنیم مشکل درست میشه؟»). The game panel
    used to only SAY «بنویس تاس 5000000», so the player had to
    type a command and the table landed as a separate message.
    Presets are multiples of the minimum entry so they follow
    MIN_ENTRY if it ever changes."""
    return [settings.min_entry * mult for mult in (1, 2, 4, 10, 20)]


def _amount_label(amount: int) -> str:
    if amount % 1_000_000 == 0:
        return f"🪙 {amount // 1_000_000} میلیون"
    return f"🪙 {fmt(amount)}"


def _amount_button_rows(callback_for) -> list[list[InlineKeyboardButton]]:
    """Preset amount buttons, blue/green checkerboard, two per row.
    ``callback_for(amount)`` builds the callback_data."""
    buttons = [
        _btn(_amount_label(amount), callback_for(amount),
             style="primary" if i % 2 == 0 else "success", emoji="coin")
        for i, amount in enumerate(_amount_presets())
    ]
    return [buttons[i:i + 2] for i in range(0, len(buttons), 2)]


def _mini_game_text(game: str, coin_side: str | None = None) -> str:
    _cmd, _example, howto = MINI_GAMES[game]
    side_line = f"\nانتخاب تو: {coin_side}" if coin_side else ""
    return (f"{services.game_label(game)} 🪙\n➖➖➖➖➖➖➖➖➖➖\n"
            f"مبلغ شرط رو با دکمه‌ها انتخاب کن 👇{side_line}\n"
            "یا «مبلغ دلخواه» رو بزن؛ کوتاه هم می‌شه، برای مثال: \u200f10م، \u200f10m، \u200f10b.\n"
            f"حداقل مبلغ شرط: {fmt(settings.min_entry)} میوپوینت\n"
            f"{howto}")


def _mini_game_keyboard(game: str,
                        coin_side: str | None = None) -> InlineKeyboardMarkup:
    if game == "coin" and coin_side is None:
        # شیر یا خط: pick a side first, then the amount panel.
        return InlineKeyboardMarkup([
            [_btn("🪙 شیر", "game:coin:side:shir", style="primary",
                  emoji="coin"),
             _btn("🪙 خط", "game:coin:side:khat", style="success",
                  emoji="coin")],
            [_btn("⬅️ برگرد", "prof:back", style="danger")],
        ])
    if game == "coin":
        side = "shir" if coin_side == "شیر" else "khat"
        rows = _amount_button_rows(
            lambda amount: f"game:coin:amt:{side}:{amount}")
        rows.append([_btn("💸 مبلغ دلخواه", f"game:coin:custom:{side}",
                          style="success", emoji="money")])
        rows.append([_btn("⬅️ برگرد", "game:coin", style="danger")])
    else:
        rows = _amount_button_rows(
            lambda amount: f"game:{game}:amt:{amount}")
        rows.append([_btn("💸 مبلغ دلخواه", f"game:{game}:custom",
                          style="success", emoji="money")])
        rows.append([_btn("⬅️ برگرد", "prof:back", style="danger")])
    return InlineKeyboardMarkup(rows)


def _profile_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn("🧾 تاریخچه", "prof:history", style="primary"),
         _btn("🏦 تاریخچه بانک", "prof:bank_history", style="success")],
        [_btn("تیکت پشتیبانی", "prof:ticket", style="primary")],
        [_btn("⬅️ برگرد", "prof:back", style="danger")],
    ])


async def profile_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = await _ensure_user(update)
    if user is None or update.message is None:
        return
    stats = await db.profile_stats(int(user["telegram_id"]))
    text = services.profile_text(stats)
    await update.message.reply_text(
        text, reply_markup=_profile_keyboard(), entities=_ents(text))


async def history_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE,
                      bank_only: bool = False) -> None:
    user = await _ensure_user(update)
    if user is None or update.message is None:
        return
    rows = await db.user_history(int(user["telegram_id"]), bank_only=bank_only)
    text = services.history_text(rows, bank_only=bank_only)
    await update.message.reply_text(text, entities=_ents(text))


async def _create_ticket(update: Update, context: ContextTypes.DEFAULT_TYPE,
                         user: dict, message: str,
                         panel_message_id: int | None = None) -> None:
    ticket_id = await db.create_ticket(int(user["telegram_id"]), message)
    confirm = (f"تیکتت ثبت شد 🪙\nشماره تیکت: #{ticket_id}\n"
               "ادمین بررسی می‌کنه و جوابش تو پیوی بات برات میاد.")
    # Saeed, 2026-12-18 ~17:08 Tehran: «اینم تو پنل جدا نیاد تو
    # همون پنل اصلی ثبت تیکت بیاد» — when the ticket was written
    # as a reply to the ticket panel, the confirmation edits THAT
    # panel in place. Inline «تیکت پشتیبانی <متن>» has no panel,
    # so it still replies; a deleted panel falls back to a reply
    # so the player still sees his ticket number.
    edited = False
    if panel_message_id is not None:
        try:
            await context.bot.edit_message_text(
                chat_id=update.effective_chat.id,
                message_id=int(panel_message_id),
                text=confirm,
                reply_markup=InlineKeyboardMarkup(
                    [[_btn("⬅️ برگرد", "prof:show", style="danger")]]),
                entities=_ents(confirm))
            edited = True
        except Exception:
            pass
    if not edited:
        await update.message.reply_text(confirm, entities=_ents(confirm))
    name = user.get("first_name") or user.get("username") or user["telegram_id"]
    note = (f"تیکت پشتیبانی جدید #{ticket_id}\n👤 {name} ({user['telegram_id']})\n"
            f"{message}\n\nبرای جواب: پنل مدیریت ⬅️ تیکت‌های پشتیبانی")
    targets = {settings.owner_id} | {int(a["telegram_id"]) for a in await db.list_admins()}
    for uid in targets:
        try:
            await context.bot.send_message(
                chat_id=uid, text=note,
                entities=_ents(note, mentions=[(name, user["telegram_id"])]))
        except Exception:
            pass


async def ticket_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE,
                     inline_text: str = "") -> None:
    user = await _ensure_user(update)
    if user is None or update.message is None:
        return
    if inline_text.strip():
        await _create_ticket(update, context, user, inline_text.strip())
        return
    msg = await update.message.reply_text(
        "تیکت پشتیبانی 🪙\n➖➖➖➖➖➖➖➖➖➖\n"
        "مشکلت رو در جواب همین پیام بنویس و بفرست؛ ادمین جواب می‌ده.", entities=_ents("تیکت پشتیبانی 🪙\n➖➖➖➖➖➖➖➖➖➖\n"
        "مشکلت رو در جواب همین پیام بنویس و بفرست؛ ادمین جواب می‌ده."))
    chat_id = update.effective_chat.id
    await rds.get_redis().set(
        f"support_ticket:{chat_id}:{int(user['telegram_id'])}",
        json.dumps({"panel_message_id": msg.message_id}),
        ex=settings.table_ttl_seconds)


async def _ticket_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    msg = update.message
    if msg is None or msg.reply_to_message is None or not msg.text:
        return False
    user = await _ensure_user(update)
    if user is None:
        return False
    chat_id = update.effective_chat.id
    key = f"support_ticket:{chat_id}:{int(user['telegram_id'])}"
    raw = await rds.get_redis().get(key)
    if not raw:
        return False
    try:
        state = json.loads(raw)
    except ValueError:
        return False
    if state.get("panel_message_id") != msg.reply_to_message.message_id:
        return False
    await rds.get_redis().delete(key)
    await _create_ticket(update, context, user, msg.text.strip(),
                         panel_message_id=int(state["panel_message_id"]))
    return True



def _charge_keyboard() -> InlineKeyboardMarkup:
    """شارژ سریع (Saeed, 2026-12-14): insufficient balance gets a
    one-tap bank/charge button instead of a dead-end error."""
    return InlineKeyboardMarkup([[
        _btn("💰 شارژ سریع", "bank:open", style="success", emoji="money")]])


def _insufficient_text(balance: int | None = None) -> str:
    text = "❌ موجودیت برای مبلغ شرط این میز کافی نیست."
    if balance is not None:
        text += f"\nموجودی شما: 💰 {fmt(int(balance))} میوپوینت"
    return text + "\nاز دکمه زیر سریع شارژ کن 👇"


async def _announce_big_table(context, table: dict) -> None:
    """اعلان میز باز (Saeed, 2026-12-14): entry >= 50M gets a
    group announcement so players notice the big table."""
    try:
        if int(table["entry_amount"]) < 50_000_000:
            return
        text = (f"🔥 میز بزرگ {services.game_label(table.get('game'))} باز شد!\n"
                f"💸 مبلغ شرط: {fmt(int(table['entry_amount']))} میوپوینت\n"
                f"👑 جایزه: {fmt(int(table['prize']))} میوپوینت\n"
                "روی پنل میز بزن: پیوستن به میز قمار 👇")
        await context.bot.send_message(
            chat_id=table["chat_id"], text=text, entities=_ents(text))
    except Exception:
        pass

async def _create_mini_table(update: Update,
                             context: ContextTypes.DEFAULT_TYPE,
                             user: dict, game: str, amount: int,
                             panel_message_id: int,
                             coin_side: str | None = None) -> str | None:
    """Create a mini-game table INSIDE its panel (the panel message
    is edited into the table by _send_table). Returns None on
    success, or a Persian error text. A one-shot Redis lock per
    panel stops a double-tap on an amount button from creating —
    and deducting for — two tables."""
    chat_id = update.effective_chat.id
    user_id = int(user["telegram_id"])
    if amount < settings.min_entry:
        return _min_entry_text()
    lock_key = f"mini_create:{chat_id}:{panel_message_id}"
    claimed = await rds.get_redis().set(
        lock_key, "1", nx=True, ex=settings.table_ttl_seconds)
    if not claimed:
        return "میز این پنل قبلاً ساخته شده."
    try:
        table = await db.create_table(
            chat_id, user_id, "2", amount,
            panel_message_id=panel_message_id,
            game=game, coin_side=coin_side)
    except ValueError as exc:
        await rds.get_redis().delete(lock_key)
        if str(exc) == "already_at_table":
            return ALREADY_AT_TABLE_TEXT
        return "❌ موجودیت برای مبلغ شرط این میز کافی نیست."
    await rds.get_redis().delete(f"mini_panel:{chat_id}:{user_id}")
    await rds.get_redis().delete(f"mini_amount:{chat_id}:{user_id}")
    await _send_table(update, context, table)
    return None


async def _mini_amount_reply(update: Update,
                             context: ContextTypes.DEFAULT_TYPE) -> bool:
    """«مبلغ دلخواه» on a mini-game panel: the player replies to
    the panel with just the amount; the table then edits that
    same panel instead of opening a new one."""
    msg = update.message
    if msg is None or msg.reply_to_message is None or not msg.text:
        return False
    user = await _ensure_user(update)
    if user is None:
        return False
    chat_id = update.effective_chat.id
    user_id = int(user["telegram_id"])
    raw = await rds.get_redis().get(f"mini_amount:{chat_id}:{user_id}")
    if not raw:
        return False
    try:
        state = json.loads(raw)
    except ValueError:
        return False
    if state.get("panel_message_id") != msg.reply_to_message.message_id:
        return False
    game = state.get("game")
    if game not in MINI_GAMES:
        return False
    text = msg.text.strip()
    amount = (int(user["balance"]) if _norm_digits(text) in ("همه", "all")
              else _parse_coin_amount(text))
    if amount is None:
        await _edit_reply_panel(
            update, context, state.get("panel_message_id"),
            "❌ مبلغ رو درست بفرست، برای مثال: \u200f5000000، \u200f10م، \u200f10m، \u200f10b\n"
            "دوباره در جواب همین پنل بفرست 👇",
            _mini_game_keyboard(game, state.get("coin_side")))
        return True
    error = await _create_mini_table(
        update, context, user, game, amount,
        int(state["panel_message_id"]), state.get("coin_side"))
    if error:
        await _edit_reply_panel(
            update, context, state.get("panel_message_id"),
            f"{error}\nیه مبلغ دیگه در جواب همون پنل بفرست 👇\n{AMOUNT_HINT}",
            _mini_game_keyboard(game, state.get("coin_side")))
    return True


async def mini_game_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE,
                        game: str, rest: str) -> None:
    """`<بازی> <مبلغ>` — 2-player mini-game duel (dice/bowling/
    basketball/dart/coin). Coin also takes the creator's side:
    `شیر و خط 5000000 شیر` (side may come before the amount too)."""
    user = await _ensure_user(update)
    if user is None or update.message is None:
        return
    msg = update.message
    parts = rest.split()
    coin_side = None
    if game == "coin":
        sides = [w for w in parts if w in ("شیر", "خط")]
        coin_side = sides[0] if sides else None
        parts = [w for w in parts if w not in ("شیر", "خط")]
    if not parts or (game == "coin" and coin_side is None):
        # No amount typed: same glass-button panel as the menu
        # button — the table is then created inside THIS panel.
        text = _mini_game_text(game, coin_side)
        await msg.reply_text(
            text, reply_markup=_mini_game_keyboard(game, coin_side),
            entities=_ents(text))
        return
    arg = _norm_digits(parts[0])
    amount = int(user["balance"]) if arg in ("همه", "all") else _parse_transfer_amount(parts[0])
    if amount is None:
        await msg.reply_text("❌ مبلغ رو عدد بفرست، برای مثال: \u200f5000000، \u200f10م، \u200f10m، \u200f10b", entities=_ents("❌ مبلغ رو عدد بفرست، برای مثال: \u200f5000000، \u200f10م، \u200f10m، \u200f10b"))
        return
    if amount < settings.min_entry:
        await msg.reply_text(f"{_min_entry_text()}\nموجودی شما: 💰 {fmt(int(user['balance']))}", entities=_ents(f"{_min_entry_text()}\nموجودی شما: 💰 {fmt(int(user['balance']))}"))
        return
    # Saeed 2026-12-14: one panel for the whole game. If this table
    # was started from the قمار menu button, the menu panel's
    # message id was stashed in Redis — the table edits THAT panel
    # instead of opening a new one (see _send_table).
    panel_message_id = None
    mini_key = f"mini_panel:{update.effective_chat.id}:{int(user['telegram_id'])}"
    raw = await rds.get_redis().get(mini_key)
    if raw:
        try:
            stash = json.loads(raw)
        except ValueError:
            stash = {}
        if stash.get("game") == game:
            panel_message_id = stash.get("panel_message_id")
            await rds.get_redis().delete(mini_key)
    try:
        table = await db.create_table(
            update.effective_chat.id, int(user["telegram_id"]), "2", amount,
            panel_message_id=panel_message_id,
            game=game, coin_side=coin_side)
    except ValueError as exc:
        if str(exc) == "already_at_table":
            await msg.reply_text(ALREADY_AT_TABLE_TEXT,
                                 entities=_ents(ALREADY_AT_TABLE_TEXT))
            return
        text = _insufficient_text(int(user["balance"]))
        await msg.reply_text(text, reply_markup=_charge_keyboard(),
                             entities=_ents(text))
        return
    await _send_table(update, context, table)


# --- موجودی ------------------------------------------------------------------

async def balance_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = await _ensure_user(update)
    if user is None or update.message is None:
        return
    # Saeed 2026-12-30: green balance button = premium coin
    # (5825623013852192219, config emoji_coin) beside the number;
    # the label is ONLY the number, no «میو پوینت». Title stays
    # «💰 موجودی شما:».
    keyboard = InlineKeyboardMarkup([[
        _btn(f"{fmt(int(user['balance']))}", "noop", style="success",
             emoji="coin")
    ]])
    await update.message.reply_text(
        "💰 موجودی شما:", reply_markup=keyboard, entities=_ents("💰 موجودی شما:"))


# --- بانک --------------------------------------------------------------------

def _bank_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        # Saeed 2026-12-22: deposit green with premium ➕ (plus);
        # withdraw BUTTON red ('danger') with the red premium ➖
        # (line) icon BEFORE the label like the plus — «منها چرا
        # پشت کلمه برداشته بیاد جلوش مثل مثبت، منفی قرمز
        # پریمیوم باشه». Label carries no unicode ➖ of its own,
        # so the minus cannot render behind the word.
        [_btn("➕ واریز", "bank:deposit", style="success", emoji="plus"),
         _btn("برداشت", "bank:withdraw", style="danger", emoji="line")],
        # Saeed 2026-12-24: change-account button icon is the card
        # premium emoji 5888625992196431593 (config emoji_card);
        # 💳 in the label is the plain fallback, stripped when the
        # premium icon attaches.
        [_btn("💳 تغییر شماره حساب", "bank:change_account",
              style="primary", emoji="card")],
        # Saeed 2026-12-18: no copy-intermediary button on the main
        # bank panel — it stays only in the deposit guide.
        [_btn("⬅️ برگرد", "bank:back")],
    ])


async def _bank_withdraw_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Handle a reply to the withdraw prompt with an amount.

    Saeed, 2026-12-11: when a player withdraws, the amount IS
    deducted from their balance (atomically, via db.withdraw_deduct —
    the same double-spend guard as a table entry). The request is
    then registered for admin review. Saeed, 2026-12-12 ~00:16
    Tehran: every request gets a sequential number from #1
    (withdraw_no_seq, NOT the shared transactions id) — the user
    sees it in the confirmation and admins see it in the panel.
    Returns True if the message was a withdraw reply (handled).
    """
    msg = update.message
    if msg is None or msg.reply_to_message is None or not msg.text:
        return False
    user = await _ensure_user(update)
    if user is None:
        return False
    chat_id = update.effective_chat.id
    user_id = int(user["telegram_id"])
    raw = await rds.get_redis().get(f"bank_withdraw:{chat_id}:{user_id}")
    if not raw:
        return False
    try:
        state = json.loads(raw)
    except ValueError:
        return False
    if state.get("panel_message_id") != msg.reply_to_message.message_id:
        return False
    if _is_deposit_guide_reply(msg):
        # The same panel message now shows the deposit or
        # change-account guide — this is NOT a withdraw reply and
        # must never get the withdrawal-amount error (Saeed,
        # 2026-12-18). Drop the stale prompt and stay silent.
        await rds.get_redis().delete(
            f"bank_withdraw:{chat_id}:{user_id}")
        return False
    amount = _parse_coin_amount(msg.text.strip())
    panel_id = state.get("panel_message_id")
    if amount is None:
        await _edit_reply_panel(update, context, panel_id,
            "❌ مبلغ برداشت رو درست بفرست، برای مثال: \u200f5000000، \u200f10م، \u200f10m، \u200f10b\n"
            "دوباره در جواب همین پنل بفرست 👇", _back_keyboard("bank:open"))
        return True
    if amount < settings.min_entry:
        await _edit_reply_panel(update, context, panel_id,
            f"❌ حداقل برداشت {fmt(settings.min_entry)} میوپوینت است.\n"
            f"یه مبلغ بالاتر در جواب همین پنل بفرست 👇\n{AMOUNT_HINT}",
            _back_keyboard("bank:open"))
        return True
    if amount > int(user["balance"]):
        await _edit_reply_panel(update, context, panel_id,
            "❌ موجودیت برای این برداشت کافی نیست.\n"
            f"موجودی شما: 💰 {fmt(int(user['balance']))}\n"
            f"یه مبلغ کمتر در جواب همین پنل بفرست 👇\n{AMOUNT_HINT}",
            _back_keyboard("bank:open"))
        return True
    # Claim the prompt atomically (GETDEL) BEFORE deducting: two
    # copies of the same reply racing each other must not deduct
    # twice — only the one that wins the claim proceeds.
    claimed = await rds.get_redis().getdel(f"bank_withdraw:{chat_id}:{user_id}")
    if not claimed:
        return True  # already handled by the racing copy
    # Deduct NOW, atomically — if the balance dropped in the meantime
    # (e.g. the player joined a table), withdraw_deduct() returns None.
    # It also hands out the next sequential withdrawal number (#N)
    # in the same transaction, so a failed deduct never burns a number.
    result = await db.withdraw_deduct(user_id, amount)
    if result is None:
        # Restore the prompt so the player can retry a lower amount.
        await rds.get_redis().set(
            f"bank_withdraw:{chat_id}:{user_id}", claimed,
            ex=settings.table_ttl_seconds)
        await _edit_reply_panel(update, context, panel_id,
            "❌ موجودیت برای این برداشت کافی نیست.\n"
            f"موجودی شما: 💰 {fmt(int(user['balance']))}\n"
            f"یه مبلغ کمتر در جواب همین پنل بفرست 👇\n{AMOUNT_HINT}",
            _back_keyboard("bank:open"))
        return True
    # withdraw_deduct returns (new_balance, withdraw_no, fee_amount);
    # fee_amount is the fee frozen on the row at deduct time, so the
    # owner alert below quotes exactly what approval will credit him.
    new_balance, withdraw_no, fee_amount = result
    await rds.get_redis().delete(f"bank_withdraw:{chat_id}:{user_id}")
    # Exact panel (Saeed 2026-12-30).
    confirm = (
        "✅ درخواست برداشت ثبت شد.\n"
        f"🧾 شماره برداشت: #{withdraw_no}\n"
        f"💸 کارمزد برداشت: {fmt(int(fee_amount))} میوپوینت\n"
        f"💰 مبلغ برداشت شده: {fmt(amount)} میوپوینت\n"
        f"🪙 موجودی جدید: {fmt(new_balance)} میوپوینت\n"
        "در حال بررسی توسط ادمین...")
    # Saeed, 2026-12-18 ~17:05 Tehran: «این تو همون پنل اصلی
    # برداشت بیاد نه پنل جدا» — the confirmation edits the main
    # withdraw panel in place, never a separate message. Only if
    # that panel is gone (deleted) fall back to a reply, so the
    # player still gets a clear notice that he was charged.
    try:
        await context.bot.edit_message_text(
            chat_id=chat_id,
            message_id=int(state["panel_message_id"]),
            text=confirm,
            reply_markup=InlineKeyboardMarkup(
                [[_btn("بازگشت", "bank:open", style="danger")]]),
            entities=_ents(confirm))
    except Exception:
        await msg.reply_text(confirm, entities=_ents(confirm))
    # Push the request to Saeed's private chat (2026-12-14 ~18:00
    # Tehran: «هر کی درخواست برداشت داد بات بفرسته واسمون چک کنیم
    # بعد دستی واریز کنیم» + «بات بفرسته تو پیوی») — the bot cannot
    # pay out by itself, so he checks and pays manually. Owner only,
    # not admins: private chat is owner-only and the note carries the
    # player's account number. A failed alert must not undo the
    # withdrawal (already deducted); it stays visible in the admin
    # panel's «برداشت‌های اخیر» either way.
    try:
        note = services.owner_withdrawal_text(
            user, amount, fee_amount, new_balance, withdraw_no)
        await context.bot.send_message(
            chat_id=settings.owner_id, text=note, entities=_ents(note))
    except Exception:
        pass
    return True


async def _bank_change_account_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Legacy typed change-account prompt: never registers.

    A hand-typed account number proves nothing (final audit
    2026-12-18) — registration is only via replying «ثبت حساب» to
    the player's own Meowie panel. Any stale prompt state just
    re-shows that guide in the same panel."""
    msg = update.message
    if msg is None or msg.reply_to_message is None or not msg.text:
        return False
    user = await _ensure_user(update)
    if user is None:
        return False
    chat_id = update.effective_chat.id
    user_id = int(user["telegram_id"])
    raw = await rds.get_redis().get(f"bank_change_account:{chat_id}:{user_id}")
    if not raw:
        return False
    try:
        state = json.loads(raw)
    except ValueError:
        return False
    if state.get("panel_message_id") != msg.reply_to_message.message_id:
        return False
    # Hand-typed numbers NEVER register (final audit 2026-12-18):
    # typing another player's account number would let the typer
    # claim that player's deposits. Registration is only via the
    # Meowie panel reply («ثبت حساب»), which proves ownership.
    await rds.get_redis().delete(f"bank_change_account:{chat_id}:{user_id}")
    await _edit_reply_panel(update, context, state.get("panel_message_id"),
        services.CHANGE_ACCOUNT_GUIDE_TEXT, _back_keyboard("bank:open"))
    return True


async def bank_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """`بانک` — deposit guide from the 12:11 screenshot (Meo Love Casino)."""
    user = await _ensure_user(update)
    if user is None or update.message is None:
        return
    btext = services.bank_text(user.get("bank_account"), int(user["balance"]))
    code = (str(user["bank_account"]),) if user.get("bank_account") else ()
    await update.message.reply_text(
        btext, reply_markup=_bank_keyboard(), entities=_ents(btext, code=code)
    )


def _from_own_bot(context: ContextTypes.DEFAULT_TYPE, from_user) -> bool:
    """True when a message came from THIS casino bot itself.

    2026-12-18 exploit: our own deposit-guide panel was parsed as a
    Meowie receipt and any reply to it credited 5,000,000 free.
    Our own panels are never deposit proof, in any claim path."""
    own_id = getattr(getattr(context, "bot", None), "id", None)
    return (from_user is not None and own_id is not None
            and int(from_user.id) == int(own_id))


def _is_deposit_guide_reply(msg) -> bool:
    """True when the message replies to a bank GUIDE panel.

    Saeed, 2026-12-18: «وقتی ریپلای میزنم رو پنل راهنما واریز چیزی
    نیاد، مثلاً یه ریپلای الکی میزنم» — ANY reply to the guide
    panel (fake text, «ثبت تراکنش», a game emoji, a command) is
    ignored in complete silence: no error, no manual-approval
    request, no panel. The guide is instructions only; the real
    flow is forwarding Meowie's «تراکنش های اخیر» panel.

    Same day, follow-up: replying to the deposit panel OR the
    change-account panel showed the withdrawal-amount error
    («مبلغ برداشت رو درست بفرست») — that error belongs ONLY to
    the withdraw panel. All bank screens edit the SAME panel
    message, so a stale withdraw prompt matched replies to the
    other screens. The change-account guide is therefore silent
    too, and navigating away from withdraw clears its prompt
    state (see the bank callbacks)."""
    rep = getattr(msg, "reply_to_message", None)
    if rep is None or rep.from_user is None \
            or not rep.from_user.is_bot:
        return False
    text = rep.text or rep.caption or ""
    return (("شماره حساب واسطه" in text
             and ("خزانه" in text or "حداقل واریز" in text))
            or "راهنمای تغییر حساب" in text)


def _is_bank_bot(from_user) -> bool:
    """True only for a real Meowie bank bot (username whitelist).

    SECURITY (audit 2026-12-18): BANK_BOT_USERNAME is empty in
    production, so receipt claims accepted a receipt from ANY bot
    — a player could add their own fake-receipt bot to a group
    with the casino bot, post a forged «تراکنش موفقیت آمیز بود»
    receipt for any amount, reply to it and mint free balance.
    The forwarded-panel path already whitelisted the five real
    Meowie bots; now every deposit-proof path does."""
    if from_user is None or not getattr(from_user, "is_bot", False):
        return False
    uname = (getattr(from_user, "username", "") or "").lower()
    # Union, not override (Saeed 2026-12-31): a stale/wrong
    # BANK_BOT_USERNAME on the host used to blind the bot to the
    # real Meowie panel even though its username is whitelisted.
    # The five known bank bots always count; the env value can only
    # ADD a username, never remove the known ones.
    return bool(uname) and (
        uname in settings.bank_bot_usernames
        or (bool(settings.bank_bot_username)
            and uname == settings.bank_bot_username.lower()))


async def _observe_bank_panel(update: Update, context) -> None:
    """Record ownership of a directly-seen Meowie bank panel.

    Saeed 2026-12-31: «ثبت حساب» always failed on a correct panel.
    Cause: Bot API Message.reply_to_message is never nested — the
    panel inside the player's reply carries no reply_to_message of
    its own, so the old chain check in register_account_cmd could
    never pass. The only moment the chain IS visible is when the
    panel itself arrives as a top-level message replying to the
    player; store (chat, panel message) -> player then, and let
    register_account_cmd check ownership against that mapping.

    Only a whitelisted bank bot's panel, in an allowed chat,
    replying to a non-bot player, with a readable account number,
    is recorded — a fake panel from any other bot records nothing.
    Seeing other bots' messages needs Bot-to-Bot Communication
    Mode on this bot (BotFather / setMySettings) plus admin rights
    or privacy mode off; without it this simply never fires and
    registration keeps rejecting unknown panels, as before.
    """
    msg = update.effective_message
    if msg is None or msg.from_user is None \
            or _from_own_bot(context, msg.from_user) \
            or not _is_bank_bot(msg.from_user) \
            or not _chat_is_allowed(msg.chat_id):
        return
    src = getattr(getattr(msg, "reply_to_message", None),
                  "from_user", None)
    if src is None or getattr(src, "is_bot", False):
        return
    panel_text = msg.text or msg.caption or ""
    if not panel_text or _account_from_panel(panel_text) is None:
        return
    await db.record_bank_panel_owner(
        int(msg.chat_id), int(msg.message_id), int(src.id))


def _parse_deposit_receipt(panel_text: str) -> int | None:
    """Deposit amount off a Meowie receipt (rules.deposit_receipt_amount).

    Also accepts the known intermediary 445566778899 even if the
    Railway BANK_ACCOUNT_NUMBER env differs (2026-12-14 23:06)."""
    return (rules.deposit_receipt_amount(
                panel_text, settings.bank_account_number)
            or rules.deposit_receipt_amount(panel_text, "445566778899")
            # Automatic path (Saeed, 2026-12-15): one short reply to
            # Meowie's «تراکنش‌های اخیر» panel credits instantly —
            # no amount typed, no owner approval. Manual
            # «ثبت تراکنش 8m» stays only as the unreadable fallback.
            or rules.deposit_transactions_amount(
                panel_text, settings.bank_account_number)
            or rules.deposit_transactions_amount(
                panel_text, "445566778899"))


def _deposit_tx_identity(panel_text: str, amount: int,
                         telegram_id: int) -> tuple[str | None, int]:
    """(tx_key, tx_limit) identifying one actual transfer.

    tx_key hashes source + destination + amount + the transfer's own
    date/time, so reposting the «تراکنش‌های اخیر» panel cannot credit
    the same transfer again (Saeed, 2026-12-15). tx_limit counts how
    many identical entries the panel itself lists: two real deposits
    of the same amount in the same minute both appear there, and
    both must credit — only claims beyond that count are duplicates.
    (None, 1) when the text carries no date/time (truncated panel):
    then only the per-message claim guard applies, as before.
    """
    entries = (rules.deposit_transactions_entries(
                   panel_text, settings.bank_account_number)
               or rules.deposit_transactions_entries(
                   panel_text, "445566778899"))
    latest = entries[0] if entries else None
    occurred = latest["occurred_at"] if latest else \
        rules.deposit_datetime_text(panel_text)
    if not occurred:
        return None, 1
    # Source must come from the panel/receipt itself. Falling back
    # to the claimer's telegram_id made the tx_key claimer-specific:
    # a second claimer on the same receipt got a different key and
    # credited again (no per-message unique constraint anymore).
    # No identifiable source -> (None, 1): per-message guard.
    source = (latest or {}).get("source_account") or \
        rules.deposit_receipt_payer(
            panel_text, settings.bank_account_number).get("account")
    if not source:
        return None, 1
    limit = sum(1 for e in entries
                if e["amount"] == amount
                and e["occurred_at"] == occurred
                and e.get("source_account") == source)
    import hashlib as _hl
    key = _hl.sha256(
        f"{source}|445566778899|{amount}|{occurred}".encode()
    ).hexdigest()
    return key, max(1, limit)

def _receipt_payer_matches(panel_text: str, user: dict) -> bool:
    """STRONG payer proof for auto-credit (final audit 2026-12-18).

    Only unforgeable identity counts: the receipt's source account
    equals the claimer's REGISTERED account, or a labelled telegram
    id equals the claimer. Name/@username are NOT proof (anyone can
    rename themselves; usernames get recycled) and a receipt with
    no payer identity proves nothing — those used to credit the
    first claimer. Ambiguous proof never auto-credits; it falls
    back to owner manual approval (see _manual_deposit_request).
    """
    payer = rules.deposit_receipt_payer(panel_text, settings.bank_account_number)
    if payer.get("account"):
        return bool(user.get("bank_account")) and \
            payer["account"] == str(user["bank_account"])
    if payer.get("telegram_id") is not None:
        return payer["telegram_id"] == int(user["telegram_id"])
    return False


def _deposit_proof_strong(panel_text: str, receipt_msg, user: dict) -> bool:
    """May this proof auto-credit ``user`` without owner approval?

    Strong = transactions-panel source == registered account, OR
    receipt source account == registered / labelled telegram id,
    OR the Meowie receipt/panel visibly replies to the claimer's
    own message (Meowie answers the player who asked) with no
    conflicting payer identity. Anything else is ambiguous."""
    _entries = (rules.deposit_transactions_entries(
                    panel_text, settings.bank_account_number)
                or rules.deposit_transactions_entries(
                    panel_text, "445566778899"))
    if _entries:
        # A transactions panel proves ONLY its header source
        # account's owner (Saeed 2026-12-31: a player tapped
        # «تراکنش های اخیر» on another player's panel, Meowie
        # edited that panel in place, and the reply chain still
        # pointed at the panel's first owner — the tapper's
        # deposit credited that other player). Never fall through
        # to payer/reply-chain proof for a panel: source must be
        # the credited user's own registered account, full stop.
        return _panel_source_ok(panel_text, user)
    if _receipt_payer_matches(panel_text, user):
        return True
    payer = rules.deposit_receipt_payer(
        panel_text, settings.bank_account_number)
    if payer.get("account") or payer.get("telegram_id") is not None:
        return False  # identity shown but it is not the claimer's
    src_msg = getattr(receipt_msg, "reply_to_message", None) \
        if receipt_msg is not None else None
    src = getattr(src_msg, "from_user", None) if src_msg else None
    return bool(src is not None and not src.is_bot
                and int(src.id) == int(user["telegram_id"]))


async def _manual_deposit_request(update, context, user: dict,
                                  manual: int, receipt) -> None:
    """Ambiguous/unreadable deposit proof -> owner approval in PV.

    The ONLY path that credits without strong proof, and only on
    the owner's explicit tap (admin:dep is owner-only). Applies to
    the owner too: his own typed amount no longer auto-credits
    without readable proof (final audit 2026-12-18)."""
    msg = update.message
    import hashlib as _hl
    key = _hl.sha1(
        f"{msg.chat_id}:{receipt.message_id if receipt else msg.message_id}:{user['telegram_id']}".encode()
    ).hexdigest()[:12]
    fresh = await rds.get_redis().set(
        f"dep_req:{key}", "1", nx=True, ex=86400)
    if not fresh:
        err = "⚠️ این درخواست واریز قبلاً فرستاده شده."
        await msg.reply_text(err, entities=_ents(err))
        return
    name = update.effective_user.first_name or str(user["telegram_id"])
    note = (f"💰 درخواست ثبت واریز\nبازیکن: {name} "
            f"({user['telegram_id']})\nمبلغ: {fmt(manual)} میو پوینت\n"
            "رسید Meowie رو چک کن و تایید/رد کن.")
    kb = InlineKeyboardMarkup([[
        _btn("✅ تایید واریز",
             f"admin:dep:ok:{user['telegram_id']}:{manual}:{key}"
             f":{msg.chat_id}",
             style="success"),
        _btn("❌ رد واریز",
             f"admin:dep:no:{user['telegram_id']}:{manual}:{key}"
             f":{msg.chat_id}",
             style="danger")]])
    try:
        await context.bot.send_message(
            chat_id=settings.owner_id, text=note,
            reply_markup=kb,
            entities=_ents(note, mentions=[
                (name, user["telegram_id"])]))
    except Exception:
        pass
    ok = ("✉️ درخواست ثبت واریزت برای ادمین فرستاده شد؛ "
          "بعد تایید شارژ می‌شی.")
    await msg.reply_text(ok, entities=_ents(ok))


def _panel_owner_mismatch(panel_msg, user_id: int) -> bool:
    """True when a Meowie panel/receipt visibly belongs to someone
    else: Meowie replies to the requesting player's message, so a
    human reply_to author who is not the claimer = not their panel.
    No reply chain = unknown, not a mismatch (old behaviour)."""
    if panel_msg is None:
        return False
    src_msg = getattr(panel_msg, "reply_to_message", None)
    src = getattr(src_msg, "from_user", None) if src_msg else None
    return bool(src is not None and not src.is_bot
                and int(src.id) != int(user_id))


def _panel_source_ok(panel_text: str, user: dict) -> bool:
    """Transactions-panel claims: the latest entry's source account
    must be the claimer's registered account. Replying to another
    player's «تراکنش‌های اخیر» panel in the group used to credit
    the replier (the receipt payer parser finds no payer on a
    panel, so it matched anyone) — audit 2026-12-18, second pass.
    Non-panel receipts (no entries) pass here; payer/owner checks
    guard those."""
    entries = (rules.deposit_transactions_entries(
                   panel_text, settings.bank_account_number)
               or rules.deposit_transactions_entries(
                   panel_text, "445566778899"))
    if not entries:
        return True
    source = entries[0].get("source_account")
    return bool(source) and str(user.get("bank_account") or "") == source


def _panel_entries(panel_text: str):
    return (rules.deposit_transactions_entries(
                panel_text, settings.bank_account_number)
            or rules.deposit_transactions_entries(
                panel_text, "445566778899"))


def _is_transactions_panel_text(panel_text: str) -> bool:
    squashed = re.sub(r"[\s\u200c]+", "", panel_text or "")
    return "تراکنش‌هایاخیر" in squashed or "تراکنشهایاخیر" in squashed


def _other_destination_panel(panel_text: str) -> bool:
    """Transactions panel whose destination is NOT the intermediary
    (Saeed 2026-12-31): reject completely silently — no charge, no
    error, no guide, in every path."""
    return _is_transactions_panel_text(panel_text) and \
        not _panel_entries(panel_text)


async def _dep_intent_matches(chat_id, user_id, amount) -> bool:
    """True when THIS player recently typed «<amount> <intermediary>»
    — the only visible trigger proving the source owner themselves
    started this deposit (Saeed 2026-12-31: charge only when the
    player themselves pays; another player triggering «تراکنش های
    اخیر» must credit nobody). Meowie edits panels in place and
    button taps on its panel are invisible to this bot, so an
    edited panel alone never proves who triggered it."""
    try:
        raw = await rds.get_redis().get(
            f"dep_intent:{chat_id}:{int(user_id)}")
    except Exception:
        return False
    try:
        return raw is not None and int(raw) == int(amount)
    except (TypeError, ValueError):
        return False


async def _auto_charge_receipt(update: Update,
                               context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Instant deposit (Saeed, 2026-12-14 ~22:32 Tehran: «بازیکنی
    که واریز میکنه باید درجا بعد بررسی حسابش شارژ بشه ولی طول
    میکشه»): the delay was the manual «ثبت تراکنش» reply step.
    When Meowie's successful receipt lands in the group, charge
    the payer immediately — payer from the receipt text, else the
    player whose message the receipt replies to. One claim per
    receipt (db.claim_deposit), so a later «ثبت تراکنش» on the
    same receipt credits nothing twice. Unidentifiable payer:
    leave it for the manual claim, as before."""
    # effective_message: Meowie EDITS its panel into the receipt
    # (Saeed screenshot 2026-12-14 22:47 — auto-charge never fired
    # because only new messages were handled).
    msg = update.effective_message
    if msg is None or not msg.text or msg.from_user is None \
            or not msg.from_user.is_bot \
            or _from_own_bot(context, msg.from_user):
        return False
    if not _is_bank_bot(msg.from_user):
        return False
    if not _chat_is_allowed(msg.chat_id):
        return False  # receipts only auto-charge in Saeed's group
    if _other_destination_panel(msg.text):
        return True  # silent: destination is not the intermediary
    amount = _parse_deposit_receipt(msg.text)
    if amount is None or amount < settings.min_entry:
        return False
    payer = rules.deposit_receipt_payer(
        msg.text, settings.bank_account_number)
    # Transactions panel: the header source account IS the payer
    # (Saeed 2026-12-31 screenshot: his panel account
    # 334455667788, he typed «5m 445566778899» on it, but the
    # charge reply landed on Mmd's panel 100030009000 and
    # credited Mmd — Meowie edits panels in place, so the reply
    # chain belonged to the panel's first owner, not the payer).
    # Resolve the credited user from the source account first;
    # the reply chain must never override it.
    _entries = (rules.deposit_transactions_entries(
                    msg.text, settings.bank_account_number)
                or rules.deposit_transactions_entries(
                    msg.text, "445566778899"))
    _source = _entries[0].get("source_account") if _entries else None
    user = await db.find_user_by_payer(
        {"account": _source}) if _source else None
    if user is None and not _entries:
        # Strong identity only (registered source account /
        # labelled telegram id — db.find_user_by_payer no longer
        # matches on name/username, which a rename spoof could
        # steal).
        user = await db.find_user_by_payer(payer) if payer else None
    if user is None and msg.reply_to_message is not None:
        src = msg.reply_to_message.from_user
        if src is not None and not src.is_bot:
            candidate = await db.ensure_user(
                src.id, src.username, src.first_name)
            if not _deposit_proof_strong(msg.text, msg, candidate):
                return False
            user = candidate
    if _entries:
        # Strict trigger rule (Saeed 2026-12-31): a transactions
        # panel auto-charges ONLY when the source owner themselves
        # triggered it (their typed deposit intent matches). If
        # another player tapped «تراکنش های اخیر», credit NOBODY —
        # not the tapper, not the source owner. The source owner
        # can still claim by replying/forwarding the panel.
        if user is None or not await _dep_intent_matches(
                msg.chat_id, user["telegram_id"], amount):
            return False
    if user is not None and not _entries and _panel_owner_mismatch(
            msg, int(user["telegram_id"])):
        # Receipt (not panel) visibly replies to a different
        # player than the payer it would credit. Credit nobody
        # automatically. Panels are exempt: their source account
        # already fixed the payer above, and an edited-in-place
        # panel legitimately replies to its first owner.
        return False
    if user is not None and not _deposit_proof_strong(msg.text, msg, user):
        return False
    if user is not None and await db.is_banned(int(user["telegram_id"])):
        return False
    if user is None:
        note = ("💰 رسید واریز رو دیدم ولی پرداخت‌کننده از روی رسید "
                "مشخص نیست. پرداخت‌کننده پنل «تراکنش های اخیر» خودش "
                "رو فوروارد کنه تا درجا شارژ بشه، یا روی همین رسید "
                "ریپلای بزنه و بنویسه: ثبت تراکنش — برای تایید ادمین "
                "فرستاده می‌شه.")
        await msg.reply_text(note, entities=_ents(note))
        return True
    new_balance = await db.claim_deposit(
        int(user["telegram_id"]), msg.chat_id, msg.message_id, amount,
        tx_key=_deposit_tx_identity(msg.text, amount,
                                    int(user["telegram_id"]))[0],
        tx_limit=_deposit_tx_identity(msg.text, amount,
                                      int(user["telegram_id"]))[1])
    if new_balance is None:
        if _entries:
            # Saeed 2026-12-31: already charged and the source
            # owner triggers «تراکنش های اخیر» again -> say so.
            # Intent match above proves the owner triggered it;
            # another player's tap never reaches here.
            try:
                await rds.get_redis().delete(
                    f"dep_intent:{msg.chat_id}:{user['telegram_id']}")
            except Exception:
                pass
            err = "⚠️ این تراکنش قبلاً ثبت و شارژ شده."
            await msg.reply_text(err, entities=_ents(err))
        return True  # already charged (manual claim beat us)
    text = ("✅ واریزت درجا ثبت و شارژ شد 🪙\n"
            f"💰 مبلغ واریز: {fmt(amount)} میو پوینت\n"
            f"🪙 موجودی جدیدت: {fmt(new_balance)} میو پوینت")
    await msg.reply_text(text, entities=_ents(text))
    return True


async def _claim_receipt_reply(update: Update,
                               context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Any player reply to a Meowie receipt charges instantly.

    Telegram bots cannot see other bots' messages, so the receipt
    itself never reaches this bot — auto-charge on receipt arrival
    is impossible (corrected 2026-12-14 ~22:53 Tehran). The first
    player message that CAN trigger the charge is a reply to the
    receipt, so ANY reply to a valid receipt (not only the exact
    «ثبت تراکنش») claims it for the replier, payer-checked, once
    per receipt. Already-claimed receipts fall through to normal
    routing (e.g. «موجودی» still answers)."""
    msg = update.message
    if msg is None or not msg.text or msg.from_user is None \
            or msg.from_user.is_bot:
        return False
    # SECURITY (audit 2026-12-18): this runs BEFORE the
    # allowed-chat gate in on_text, so without this check a fake
    # receipt in ANY group the casino bot was added to credited.
    if not _allowed_chat(update):
        return False
    receipt = msg.reply_to_message
    if receipt is None or not receipt.text \
            or receipt.from_user is None \
            or _from_own_bot(context, receipt.from_user) \
            or not _is_bank_bot(receipt.from_user):
        return False
    if _other_destination_panel(receipt.text or receipt.caption or ""):
        return True  # silent: destination is not the intermediary
    amount = _parse_deposit_receipt(receipt.text or receipt.caption or "")
    if amount is None or amount < settings.min_entry:
        return False
    user = await _ensure_user(update)
    # Fail closed: ambiguous proof (no source account, no reply
    # chain to the claimer) never auto-credits the first claimer;
    # «ثبت تراکنش» on it routes to owner manual approval instead.
    if user is None or await db.is_banned(int(user["telegram_id"])):
        return False
    # Actor must be the source owner themselves. An edited panel
    # may still reply-chain to another player; that mismatch only
    # blocks non-panel receipts, never the source owner's own
    # reply claim (and proof below still requires source ==
    # actor's registered account, so another player gets nothing).
    if not _panel_entries(receipt.text or "") and \
            _panel_owner_mismatch(receipt, int(user["telegram_id"])):
        return False
    if not _deposit_proof_strong(receipt.text or "", receipt, user):
        return False
    new_balance = await db.claim_deposit(
        int(user["telegram_id"]), msg.chat_id, receipt.message_id, amount,
        tx_key=_deposit_tx_identity(receipt.text or "", amount,
                                    int(user["telegram_id"]))[0],
        tx_limit=_deposit_tx_identity(receipt.text or "", amount,
                                      int(user["telegram_id"]))[1])
    if new_balance is None:
        if _panel_entries(receipt.text or ""):
            # Saeed 2026-12-31: replying again on an already
            # charged «تراکنش های اخیر» panel says so (proof
            # above already fixed actor = source owner).
            err = "⚠️ این تراکنش قبلاً ثبت و شارژ شده."
            await msg.reply_text(err, entities=_ents(err))
            return True
        return False
    text = ("✅ واریزت درجا ثبت و شارژ شد 🪙\n"
            f"💰 مبلغ واریز: {fmt(amount)} میو پوینت\n"
            f"🪙 موجودی جدیدت: {fmt(new_balance)} میو پوینت")
    await msg.reply_text(text, entities=_ents(text))
    return True


async def register_tx_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """`ثبت تراکنش` — claim a Meowie deposit by replying to its receipt.

    Reply to Meowie's successful card-to-card receipt (destination =
    the intermediary account) and the amount is credited to the
    player's casino balance, once per receipt (db.claim_deposit).
    Without a valid receipt reply, keep the original 12:18-screenshot
    text and tell the player what to reply to.
    """
    user = await _ensure_user(update)
    msg = update.message
    if msg is None or user is None:
        return
    receipt = msg.reply_to_message
    if receipt is not None and _other_destination_panel(
            receipt.text or receipt.caption or ""):
        return  # silent: destination is not the intermediary
    amount = None
    if (receipt is not None and (receipt.text or receipt.caption)
            and receipt.from_user is not None
            and not _from_own_bot(context, receipt.from_user)
            and _is_bank_bot(receipt.from_user)):
        amount = _parse_deposit_receipt(receipt.text or receipt.caption or "")
    if amount is None and receipt is not None:
        # Intent amount alone is NEVER proof of payment (Saeed test,
        # 2026-12-15 02:18: typed «6m <account>», deliberately did
        # not complete the transfer, and the bot credited 6,000,000).
        # Auto-credit only when the panel itself lists a matching
        # transfer (amount + date/time) to the intermediary.
        _panel_text = receipt.text or receipt.caption or ""
        _entries = (rules.deposit_transactions_entries(
                        _panel_text, settings.bank_account_number)
                    or rules.deposit_transactions_entries(
                        _panel_text, "445566778899"))
        _intent = await rds.get_redis().get(
            f"dep_intent:{msg.chat_id}:{user['telegram_id']}")
        if _intent and _entries and not any(
                e["amount"] == int(_intent) and e["occurred_at"]
                for e in _entries):
            err = ("❌ تراکنشی با این مبلغ توی «تراکنش‌های اخیر» نیست؛ "
                   "پرداخت کامل نشده یا هنوز ثبت نشده. اول کارت‌به‌کارت "
                   "رو کامل کن، بعد روی پنل تراکنش‌های اخیر ریپلای بزن "
                   "و بنویس، برای مثال: \u200fثبت تراکنش 10م، \u200fثبت تراکنش 10m، "
                   "\u200fثبت تراکنش 10b")
            await msg.reply_text(err, entities=_ents(err))
            return
        if _entries and _intent:
            _intent = _intent if any(
                e["amount"] == int(_intent) and e["occurred_at"]
                for e in _entries) else None
        else:
            _intent = None
        if _intent:
            # SECURITY (audit 2026-12-18): the matching entry must
            # come from the claimer's OWN registered account —
            # otherwise replying «ثبت تراکنش» to another player's
            # panel with a matching intent amount stole their
            # deposit (tx_key then blocked the real payer).
            _match = [e for e in _entries
                      if e["amount"] == int(_intent)
                      and e["occurred_at"]]
            _src = _match[0].get("source_account") if _match else None
            if not _src or str(user.get("bank_account") or "") != _src:
                # No readable source = ambiguous proof: never
                # auto-credit (final audit); manual approval below
                # via the typed/intent amount.
                err = ("❌ این تراکنش از حساب ثبت‌شده تو نیست؛ "
                       "فقط پرداخت‌کننده می‌تونه ثبتش کنه.")
                await msg.reply_text(err, entities=_ents(err))
                return
            if _intent and int(_intent) >= settings.min_entry:
                _amt = int(_intent)
                new_balance = await db.claim_deposit(
                    int(user["telegram_id"]), msg.chat_id,
                    receipt.message_id, _amt,
                    tx_key=_deposit_tx_identity(
                        receipt.text or receipt.caption or "", _amt,
                        int(user["telegram_id"]))[0],
                    tx_limit=_deposit_tx_identity(
                        receipt.text or receipt.caption or "", _amt,
                        int(user["telegram_id"]))[1])
                await rds.get_redis().delete(
                    f"dep_intent:{msg.chat_id}:{user['telegram_id']}")
                if new_balance is None:
                    # This panel message was already claimed once
                    # (db.claim_deposit is unique per chat+message).
                    # Falling through to the manual owner-approval
                    # path here would let the same panel credit a
                    # second time on approval — stop instead
                    # (audit 2026-12-15, Saeed kept seeing the
                    # manual «درخواست برای ادمین» message).
                    err = "⚠️ این تراکنش قبلاً ثبت و شارژ شده."
                    await msg.reply_text(err, entities=_ents(err))
                    return
                ok = ("✅ واریزت خودکار ثبت و شارژ شد 🪙\n"
                      f"💰 مبلغ واریز: {fmt(_amt)} میو پوینت\n"
                      f"🪙 موجودی جدیدت: {fmt(new_balance)} میو پوینت")
                await msg.reply_text(ok, entities=_ents(ok))
                return
    if amount is None:
        # Manual claim «ثبت تراکنش 8m» -> owner approval in PV.
        arg_parts = (msg.text or "").strip().split()
        manual = (_parse_coin_amount(arg_parts[-1])
                  if len(arg_parts) >= 3 else None)
        if manual is None:
            _intent = await rds.get_redis().get(
                f"dep_intent:{msg.chat_id}:{user['telegram_id']}")
            if _intent:
                manual = int(_intent)
        if manual is not None and manual >= settings.min_entry:
            # No readable strong proof: owner approval only — for
            # players AND the owner (typed amount alone never
            # auto-credits anyone, final audit 2026-12-18).
            await rds.get_redis().delete(
                f"dep_intent:{msg.chat_id}:{user['telegram_id']}")
            await _manual_deposit_request(
                update, context, user, manual, receipt)
            return
    if amount is None or receipt is None:
        # Clear immediate error (2026-12-14: the old «درخواست ثبت
        # شد، در حال بررسی» text on an invalid reply made players
        # wait for a charge that was never coming).
        # Say exactly which check failed (Saeed, 2026-12-14 22:51:
        # replied «ثبت تراکنش» twice, generic error both times).
        if receipt is None:
            why = "روی هیچ پیامی ریپلای نزدی"
        elif receipt.from_user is None or not receipt.from_user.is_bot:
            why = "پیامی که روش ریپلای زدی از بات Meowie نیست"
        elif _from_own_bot(context, receipt.from_user):
            why = "این پنل راهنمای خود بات کازینوست، رسید Meowie نیست"
        elif not (receipt.text or receipt.caption):
            why = "پیام Meowie متن نداره"
        elif settings.bank_account_number not in \
                (receipt.text or receipt.caption or "") \
                and "445566778899" not in \
                (receipt.text or receipt.caption or ""):
            why = "شماره حساب واسطه تو این پیام نیست"
        elif "موفق" not in (receipt.text or receipt.caption or ""):
            why = "این پیام «تراکنش موفقیت آمیز بود» رو نداره؛ پنل راهنماست نه رسید"
        else:
            why = "مبلغ کارت‌به‌کارت از رسید خونده نشد"
        snippet = ""
        if receipt is not None and (receipt.text or receipt.caption):
            snippet = ("\nمتن پیامی که بات خوند: «"
                       + (receipt.text or receipt.caption)[:500]
                       .replace("\n", " ") + "…»")
        err = (f"❌ شارژی انجام نشد: {why}.{snippet}\n"
               "دوباره بنویس: بانک میویی، روی «تراکنش های اخیر» بزن "
               "و روی پنلش ریپلای بزن: ثبت تراکنش؛ "
               "مبلغ رو خودم می‌خونم و درجا خودکار شارژ می‌شی.\n"
               "اگه باز نشد، مبلغ رو هم بنویس، برای مثال: \u200fثبت تراکنش 10م، \u200fثبت تراکنش 10m، \u200fثبت تراکنش 10b")
        await msg.reply_text(err, entities=_ents(err))
        return
    if amount < settings.min_entry:
        await msg.reply_text(
            f"❌ حداقل واریز {fmt(settings.min_entry)} میو پوینت است.\n{AMOUNT_HINT}", entities=_ents(f"❌ حداقل واریز {fmt(settings.min_entry)} میو پوینت است.\n{AMOUNT_HINT}"))
        return
    _entries_final = _panel_entries(
        receipt.text or receipt.caption or "")
    if _entries_final and not _panel_source_ok(
            receipt.text or receipt.caption or "", user):
        # Another player's transactions panel: credit nobody, and
        # never route it to manual approval for the triggerer.
        err = ("❌ این پنل تراکنش‌های حساب ثبت‌شده تو نیست؛ "
               "فقط خود پرداخت‌کننده می‌تونه ثبتش کنه.")
        await msg.reply_text(err, entities=_ents(err))
        return
    if not _entries_final and _panel_owner_mismatch(
            receipt, int(user["telegram_id"])):
        await msg.reply_text(
            "❌ این رسید به اسم/حساب تو نیست؛ فقط پرداخت‌کننده می‌تونه "
            "ثبتش کنه. اگه شماره حسابت رو ثبت نکردی، اول از «بانک» ⬅️ "
            "«تغییر شماره حساب» ثبتش کن.", entities=_ents(
            "❌ این رسید به اسم/حساب تو نیست؛ فقط پرداخت‌کننده می‌تونه "
            "ثبتش کنه. اگه شماره حسابت رو ثبت نکردی، اول از «بانک» ⬅️ "
            "«تغییر شماره حساب» ثبتش کن."))
        return
    if not _deposit_proof_strong(receipt.text or receipt.caption or "",
                                 receipt, user):
        # Readable amount, ambiguous payer: owner manual approval,
        # never first-claimer auto-credit (final audit 2026-12-18).
        await _manual_deposit_request(update, context, user, amount, receipt)
        return
    new_balance = await db.claim_deposit(
        int(user["telegram_id"]), msg.chat_id, receipt.message_id, amount,
        tx_key=_deposit_tx_identity(receipt.text or receipt.caption or "",
                                    amount, int(user["telegram_id"]))[0],
        tx_limit=_deposit_tx_identity(receipt.text or receipt.caption or "",
                                      amount, int(user["telegram_id"]))[1])
    if new_balance is None:
        await msg.reply_text("⚠️ این تراکنش قبلاً ثبت و شارژ شده.", entities=_ents("⚠️ این تراکنش قبلاً ثبت و شارژ شده."))
        return
    await msg.reply_text(
        "✅ واریزت ثبت و شارژ شد 🪙\n"
        f"💰 مبلغ واریز: {fmt(amount)} میو پوینت\n"
        f"🪙 موجودی جدیدت: {fmt(new_balance)} میو پوینت"
    , entities=_ents("✅ واریزت ثبت و شارژ شد 🪙\n"
        f"💰 مبلغ واریز: {fmt(amount)} میو پوینت\n"
        f"🪙 موجودی جدیدت: {fmt(new_balance)} میو پوینت"))


def _account_from_panel(panel_text: str) -> str | None:
    """Read the player's own account number off a «بانک میویی» panel.

    Saeed's screenshot 2026-12-12 ~09:18: «شماره حساب رو دستی نفرست؛
    ربات اون رو از پنل بانک می‌خونه». Prefer a digit run on a line
    labelled حساب/کارت; otherwise take the longest run. Runs are
    8-16 digits (reference accounts are ~11-12 digits); the
    intermediary account is never the player's own, so it is
    excluded. Amounts with thousands separators are not account
    numbers and are skipped.
    """
    # Tiers (Saeed 2026-12-31 audit): a «شماره حساب/شماره کارت»
    # line beats any other حساب/کارت line — «موجودی حساب» amounts
    # without separators must never compete with the real number.
    numbered: list[str] = []
    labelled: list[str] = []
    plain: list[str] = []
    for line in panel_text.splitlines():
        # Translate FA/AR digits only — keep commas so amounts like
        # 1,958,979,797 are not mistaken for an account number.
        norm = line.translate(FA_DIGITS)
        for run in re.findall(r"(?<![\d,])\d(?:[ -]?\d){7,15}(?![\d,])", norm):
            digits = re.sub(r"\D", "", run)
            if not 8 <= len(digits) <= 16:
                continue
            if digits == settings.bank_account_number:
                continue
            if "شماره حساب" in line or "شماره کارت" in line:
                numbered.append(digits)
            elif "حساب" in line or "کارت" in line:
                labelled.append(digits)
            else:
                plain.append(digits)
    pool = numbered or labelled or plain
    if not pool:
        return None
    return max(pool, key=len)


def _norm_person_name(value) -> str:
    """Normalise a display name/username for panel-name matching."""
    text = str(value or "").strip().lstrip("@")
    text = (text.replace("ي", "ی").replace("ك", "ک")
            .replace("\u200c", " ").replace("\u200f", " ")
            .replace("\u200e", " "))
    # Keep letters/digits/underscore only: emoji and punctuation in
    # a Telegram display name must not break an exact name match.
    text = "".join(ch if (ch.isalnum() or ch == "_") else " "
                   for ch in text)
    return " ".join(text.split()).casefold()


def _panel_owner_name(panel_text: str) -> str | None:
    """Name on the «به نام: ...» line of a Meowie bank panel."""
    for line in panel_text.splitlines():
        if "به نام" not in line:
            continue
        for sep in (":", "："):
            if sep in line:
                name = line.split(sep, 1)[1].strip()
                return name or None
        name = line.split("به نام", 1)[1].strip(" :：")
        return name or None
    return None


def _panel_name_matches_player(panel_text: str, msg, user: dict) -> bool:
    """Fallback ownership proof when the panel was never observed.

    Saeed 2026-12-31: after deploy the panel-owner mapping was
    still empty — this bot may simply never see the bank bot's
    messages (privacy mode / bot-to-bot communication / not
    admin), so _observe_bank_panel never fires. The reply itself
    still carries the full panel text from a whitelisted bank
    bot, and the panel names its owner («به نام: Mmd»). Accept
    only an exact normalised match against this player's first
    name, full name or username; anything else rejects.
    """
    panel_name = _norm_person_name(_panel_owner_name(panel_text))
    if not panel_name:
        return False
    sender = getattr(msg, "from_user", None)
    first = getattr(sender, "first_name", None) or user.get("first_name")
    last = getattr(sender, "last_name", None)
    candidates = {
        _norm_person_name(first),
        _norm_person_name(f"{first or ''} {last or ''}"),
        _norm_person_name(getattr(sender, "username", None)
                          or user.get("username")),
    }
    candidates.discard("")
    return panel_name in candidates


def _is_register_account_command(text: str) -> bool:
    """«ثبت حساب» family, tolerant of typing variants.

    Arabic ي/ك, ZWNJ instead of space, extra spaces and trailing
    punctuation must not silently drop the command (audit
    2026-12-31). Exact command words only — extra words still
    do not match, so ordinary chat never triggers registration.
    """
    norm = " ".join(
        text.replace("ي", "ی").replace("ك", "ک")
        .replace("\u200c", " ").split()).strip(" .!؟?،")
    return norm in services.REGISTER_ACCOUNT_COMMANDS


async def register_account_cmd(update: Update,
                               context: ContextTypes.DEFAULT_TYPE) -> None:
    """«ثبت حساب» / «ثبت حساب میویی» / «ثبت کارت میویی».

    Screenshot 2026-12-12 ~09:18: sent as a REPLY to the «بانک
    میویی» panel; the bot reads the account number from that panel
    (never typed by hand; the player's own number IS shown
    in the confirmation — Saeed 2026-12-12 ~09:24) and
    saves it via db.set_bank_account.
    """
    msg = update.message
    if msg is None or not _allowed_chat(update):
        return
    user = await _ensure_user(update)
    if user is None:
        return
    replied = msg.reply_to_message

    async def _reject(reason: str, text: str, **fields) -> None:
        # Diagnostic only (Saeed 2026-12-31): each rejected
        # condition gets its own user message and log reason, so
        # a failed «ثبت حساب» says exactly which check failed.
        # Security behaviour is unchanged; the full account
        # number is never logged.
        detail = " ".join(f"{k}={v}" for k, v in fields.items())
        log.warning(
            "register_account rejected reason=%s user_id=%s "
            "chat_id=%s %s", reason, user["telegram_id"],
            getattr(msg, "chat_id", None), detail)
        full = text + "\n\n" + services.CHANGE_ACCOUNT_GUIDE_TEXT
        await msg.reply_text(full, entities=_ents(full))

    if replied is None:
        await _reject(
            "no_reply",
            "❌ این دستور ریپلای روی پنل بانک نیست؛ روی پنل "
            "«بانک میویی» ریپلای بزن و دوباره بفرست.")
        return
    if not _is_bank_bot(replied.from_user):
        _sender = replied.from_user
        _seen = (getattr(_sender, "username", "") or "").lstrip("@")
        await _reject(
            "panel_sender_not_bank_bot",
            "❌ فرستنده این پنل بات بانک مجاز نیست"
            + (f" (@{_seen})" if _seen else "")
            + "؛ پنل باید از بات بانک میویی باشه.",
            seen_username=_seen or "-",
            sender_is_bot=bool(getattr(_sender, "is_bot", False)),
            bank_bot_username_set=bool(settings.bank_bot_username))
        return
    # SECURITY (final audit 2026-12-18): only a real Meowie bank
    # panel that belongs to THIS player counts. Replying to
    # another player's panel could register their account number
    # and then claim their deposits.
    # Saeed 2026-12-31: the visible-chain proof can never pass —
    # Bot API reply_to_message is not nested, so the panel inside
    # the player's reply has no reply_to_message of its own.
    # Ownership therefore comes from the mapping recorded when
    # this bot directly saw the panel replying to its player
    # (_observe_bank_panel); the chain check stays as a fallback
    # for any update shape that does carry it. A panel recorded
    # for another player, or never seen at all, is rejected.
    _src = getattr(getattr(replied, "reply_to_message", None),
                   "from_user", None)
    _chain_ok = (_src is not None and not _src.is_bot
                 and int(_src.id) == int(user["telegram_id"]))
    _owner = None
    if not _chain_ok and getattr(replied, "message_id", None) \
            is not None:
        _owner = await db.bank_panel_owner(
            int(msg.chat_id), int(replied.message_id))
    panel_text = replied.text or replied.caption or ""
    # Fallback (Saeed 2026-12-31): if this bot never saw the bank
    # panel arrive (privacy mode / bot-to-bot communication off /
    # not admin), no owner mapping exists and registration must
    # not dead-end. A whitelisted bank panel whose «به نام» line
    # exactly matches this player's name/username, replied to by
    # that player, is accepted; account uniqueness is still
    # enforced by db.set_bank_account below. A panel recorded for
    # ANOTHER player is never rescued by the name fallback.
    _name_ok = (_owner is None and not _chain_ok
                and _panel_name_matches_player(panel_text, msg, user))
    if not _chain_ok and not _name_ok \
            and _owner != int(user["telegram_id"]):
        await _reject(
            "panel_name_mismatch" if _owner is None
            else "panel_not_reply_to_player",
            ("❌ نام داخل این پنل بانک با اسم یا یوزرنیم تو "
             "نمی‌خونه؛ اول «بانک میویی» رو بفرست، بعد روی پنلی "
             "که در جواب خودت اومد ریپلای بزن."
             if _owner is None else
             "❌ این پنل بانک ریپلای به پیام خودت نیست؛ اول "
             "«بانک میویی» رو بفرست، بعد روی پنلی که در جواب "
             "خودت اومد ریپلای بزن."),
            panel_reply_present=_src is not None,
            panel_reply_is_bot=bool(getattr(_src, "is_bot", False)),
            panel_reply_matches_player=bool(
                _src is not None
                and int(_src.id) == int(user["telegram_id"])),
            panel_owner_known=_owner is not None,
            panel_owner_matches_player=bool(
                _owner is not None
                and _owner == int(user["telegram_id"])),
            panel_name_present=_panel_owner_name(panel_text)
            is not None)
        return
    account = _account_from_panel(panel_text) if panel_text else None
    if account is None:
        await _reject(
            "account_not_in_panel",
            "❌ شماره حسابت رو از متن پنل بانک پیدا نکردم؛ "
            "یه پنل تازه با «بانک میویی» بگیر و روی همون "
            "ریپلای بزن.",
            panel_text_len=len(panel_text))
        return
    if not await db.set_bank_account(int(user["telegram_id"]), account):
        err = "❌ این شماره حساب قبلاً برای یه بازیکن دیگه ثبت شده."
        await msg.reply_text(err, entities=_ents(err))
        return
    if _name_ok and getattr(replied, "message_id", None) is not None:
        # Remember this panel's owner so the next registration
        # uses the recorded mapping, not the name fallback.
        await db.record_bank_panel_owner(
            int(msg.chat_id), int(replied.message_id),
            int(user["telegram_id"]))
    # Saeed 2026-12-12 ~09:24: show the registering player's own
    # account number in the confirmation.
    await msg.reply_text(
        "✅ شماره حسابت ثبت شد\n"
        f"🏦 شماره حساب: {account}\n"
        "میوخل حواست باشه فقط از این شماره حساب واریز انجام بدی. 😸", entities=_ents("✅ شماره حسابت ثبت شد\n"
        f"🏦 شماره حساب: {account}\n"
        "میوخل حواست باشه فقط از این شماره حساب واریز انجام بدی. 😸"))


# --- انتقال میو پوینت ---------------------------------------------------------
# Saeed, 2026-12-12 ~08:48 Tehran (Meo Love Casino screenshot):
# reply to the recipient's message with «انتقال میو پوینت 10م» —
# 10م = 10,000,000 میو پوینت, minimum transfer 1 coin (lowered
# from 1,000,000 by Saeed 2026-12-12 ~08:56, no upper limit), and a
# 10% fee is charged ON TOP to the sender (screenshot: 10,000,000
# + 1,000,000 fee = 11,000,000 deducted from the sender, new
# sender balance shown; the recipient gets the full amount).
# Routed from on_text AFTER the allowed-chat / maintenance / ban
# gates, exactly like موجودی / بانک / قمار — group members in
# Meowie Gap can transfer, a banned sender is refused, and
# maintenance mode blocks non-admins.

_TRANSFER_RE = re.compile(r"^انتقال\s*میو\s*پوینت\s+(.+)$")


def _parse_transfer_amount(raw: str) -> int | None:
    """Alias of _parse_coin_amount (transfer/mini-game call sites)."""
    return _parse_coin_amount(raw)


async def transfer_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE,
                       amount_raw: str) -> None:
    """«انتقال میو پوینت <amount>» replied to the recipient."""
    msg = update.message
    sender = update.effective_user
    if msg is None or sender is None:
        return
    reply = msg.reply_to_message
    recipient = reply.from_user if reply is not None else None
    if recipient is None:
        utext = services.transfer_usage_text()
        await msg.reply_text(utext, entities=_ents(utext))
        return
    if recipient.is_bot:
        await msg.reply_text("❌ به بات نمی‌شه میو پوینت انتقال داد.", entities=_ents("❌ به بات نمی‌شه میو پوینت انتقال داد."))
        return
    if int(recipient.id) == int(sender.id):
        await msg.reply_text("❌ به خودت نمی‌تونی میو پوینت انتقال بدی.", entities=_ents("❌ به خودت نمی‌تونی میو پوینت انتقال بدی."))
        return
    amount = _parse_transfer_amount(amount_raw)
    if amount is None:
        await msg.reply_text(
            "❌ مبلغ انتقال رو درست بفرست، برای مثال: \u200fانتقال میو پوینت 10م، \u200fانتقال میو پوینت 10m، \u200fانتقال میو پوینت 10b", entities=_ents("❌ مبلغ انتقال رو درست بفرست، برای مثال: \u200fانتقال میو پوینت 10م، \u200fانتقال میو پوینت 10m، \u200fانتقال میو پوینت 10b"))
        return
    if amount < settings.transfer_min:
        await msg.reply_text(
            f"❌ حداقل انتقال {fmt(settings.transfer_min)} میوپوینت است.\n{AMOUNT_HINT}", entities=_ents(f"❌ حداقل انتقال {fmt(settings.transfer_min)} میوپوینت است.\n{AMOUNT_HINT}"))
        return
    # Fee rounds UP (Saeed 2026-12-12 ~08:59 Tehran): even under
    # 10 coins the 10% fee must still be deducted, never 0 —
    # so 1-10 coins => 1 coin fee, 11-20 => 2, and so on.
    fee = rules.transfer_fee(amount, settings.transfer_fee_percent)
    total = amount + fee
    await _ensure_user(update)
    # Recipient account is created on first sight (balance 0),
    # like any player the bot meets.
    await db.ensure_user(int(recipient.id), recipient.username,
                         recipient.first_name)
    result = await db.transfer(int(sender.id), int(recipient.id), amount, fee)
    if result is None:
        balance = await db.get_balance(int(sender.id))
        await msg.reply_text(
            "❌ موجودیت برای این انتقال کافی نیست.\n"
            f"💰 مبلغ {fmt(amount)} + کارمزد {fmt(fee)} = "
            f"{fmt(total)} میوپوینت لازمه.\n"
            f"موجودی شما: 💰 {fmt(balance)}", entities=_ents("❌ موجودیت برای این انتقال کافی نیست.\n"
            f"💰 مبلغ {fmt(amount)} + کارمزد {fmt(fee)} = "
            f"{fmt(total)} میوپوینت لازمه.\n"
            f"موجودی شما: 💰 {fmt(balance)}"))
        return
    sender_balance, _recipient_balance = result
    name = recipient.first_name or recipient.username or str(recipient.id)
    text = services.transfer_done_text(
        name, amount, fee, total, sender_balance, recipient_id=recipient.id)
    await msg.reply_text(text, entities=_ents(text))


def _min_entry_text() -> str:
    return (f"❌ حداقل مبلغ شرط {fmt(settings.min_entry)} میوپوینت است.\n"
            + AMOUNT_HINT)


def _entry_keyboard() -> InlineKeyboardMarkup:
    # Saeed 2026-12-18 msg 2215: «نه خوشم نیومد برگرده به حالت
    # قبلی» — the 3x2 six-game button grid (msg 2210) is removed;
    # back to the previous single full-width green
    # «🎮 همه بازی‌ها» button (menu:all edits this panel into
    # the full menu).
    return InlineKeyboardMarkup([
        [_btn("🎮 همه بازی‌ها", "menu:all", style="success",
              emoji="game")],
    ])


def _menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn("🎰 گردونه شانس", "wheel:open", style="success", emoji="wheel")],
        [_btn("🎲 تاس", "game:dice", style="primary"), _btn("🎳 بولینگ", "game:bowling", style="success")],
        [_btn("🏀 بسکتبال", "game:basketball", style="success"), _btn("🎯 دارت", "game:dart", style="primary")],
        [_btn("🪙 شیر یا خط", "game:coin", style="success", emoji="coin_flip"),
         _btn("⚽ پنالتی", "game:penalty", style="primary", emoji="football")],
        [_btn("🔒 میز خصوصی", "private:open", style="primary")],
        [_btn("🏦 بانک", "bank:open", style="primary", emoji="bank"), _btn("🧾 تاریخچه", "prof:history", style="success")],
        [_btn("👤 پروفایل", "prof:show", style="success"),
         _btn("✍️ قوانین کازینو", "rules:show", style="primary")],
    ])


def _setup_keyboard(draft: dict | None = None) -> InlineKeyboardMarkup:
    if draft and draft.get("awaiting") == "count":
        # Saeed 2026-12-30: «2» and «3» side by side, «2 Vs 2»
        # full width below them.
        return InlineKeyboardMarkup([
            [_btn("2", "wheel:count:2", style="primary"),
             _btn("3", "wheel:count:3", style="success")],
            [_btn("2 Vs 2", "wheel:count:2v2", style="primary")],
            [_btn("⬅️ برگرد", "wheel:setup_back", style="danger")],
        ])
    if draft and draft.get("awaiting") == "amount":
        # Same glass amount buttons as the mini games (Saeed,
        # 2026-12-14 ~21:00) — no typed command, table stays in
        # this panel. «مبلغ دلخواه» = reply to the panel.
        rows = _amount_button_rows(lambda amount: f"wheel:amt:{amount}")
        rows.append([_btn("💸 مبلغ دلخواه", "wheel:custom",
                          style="success", emoji="money")])
        rows.append([_btn("⬅️ برگرد", "wheel:setup_back",
                          style="danger")])
        return InlineKeyboardMarkup(rows)
    # Reference layout (Saeed 2026-12-14 ~21:03): full-width red
    # stacked buttons, ❌ until set then ✅/green, back at the bottom.
    entry_set = bool(draft and draft.get("entry"))
    count_set = bool(draft and draft.get("mode"))
    return InlineKeyboardMarkup([
        [_btn(f"{'✅' if entry_set else '❌'} تغییر مبلغ ورودی",
              "wheel:amount",
              style="success" if entry_set else "danger")],
        [_btn(f"{'✅' if count_set else '❌'} تعیین تعداد بازیکن",
              "wheel:count",
              style="success" if count_set else "danger")],
        [_btn("⬅️ برگرد", "prof:back", style="danger")],
    ])


async def _edit_setup(context: ContextTypes.DEFAULT_TYPE,
                      chat_id: int, draft: dict) -> None:
    panel_id = draft.get("panel_message_id")
    if not panel_id:
        return
    stext = services.setup_text(
        draft.get("entry"), draft.get("mode"), draft.get("awaiting"))
    try:
        await context.bot.edit_message_text(
            chat_id=chat_id, message_id=panel_id,
            text=stext, reply_markup=_setup_keyboard(draft),
            entities=_ents(stext),
        )
    except Exception:
        pass


async def _maybe_create_table(update: Update, context: ContextTypes.DEFAULT_TYPE,
                              user: dict, draft: dict) -> bool:
    """Create the table once both entry and mode are set. Returns True
    if a table was created. Enforces the minimum entry (5,000,000)."""
    entry = draft.get("entry")
    mode = draft.get("mode")
    if not entry or not mode:
        return False
    chat_id = update.effective_chat.id
    user_id = int(user["telegram_id"])
    if int(entry) < settings.min_entry:
        await _edit_reply_panel(update, context, draft.get("panel_message_id"),
                                _min_entry_text(), _setup_keyboard(draft))
        return False
    # Serialize per user and re-read the draft inside the lock: the
    # amount reply and the mode tap can race, and both must not
    # create (and deduct for) a table from the same draft.
    async with rds.user_lock(user_id):
        fresh = await rds.get_setup(chat_id, user_id)
        if not fresh or fresh.get("entry") != entry \
                or fresh.get("mode") != mode:
            return False  # already created/cleared by the racing call
        try:
            table = await db.create_table(
                chat_id, user_id, mode, int(entry),
                fresh.get("panel_message_id"))
        except ValueError as exc:
            if str(exc) == "already_at_table":
                await _edit_reply_panel(
                    update, context, fresh.get("panel_message_id"),
                    ALREADY_AT_TABLE_TEXT, _setup_keyboard(fresh))
            elif str(exc) == "below_min_entry":
                await _edit_reply_panel(
                    update, context, fresh.get("panel_message_id"),
                    _min_entry_text(), _setup_keyboard(fresh))
            else:
                text = _insufficient_text(int(user["balance"]))
                await _edit_reply_panel(
                    update, context, fresh.get("panel_message_id"),
                    text, _charge_keyboard())
            return False
        await rds.clear_setup(chat_id, user_id)
    await _send_table(update, context, table)
    return True


async def panel_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Handle a reply to the setup panel (amount entry). Returns True
    if the message was a panel reply (handled), False otherwise."""
    msg = update.message
    if msg is None or msg.reply_to_message is None or not msg.text:
        return False
    user = await _ensure_user(update)
    if user is None:
        return False
    chat_id = update.effective_chat.id
    user_id = int(user["telegram_id"])
    draft = await rds.get_setup(chat_id, user_id)
    if not draft:
        return False
    if draft.get("panel_message_id") != msg.reply_to_message.message_id:
        return False
    if draft.get("awaiting") != "amount":
        return False
    amount = _parse_coin_amount(msg.text.strip())
    if amount is None:
        await _edit_reply_panel(update, context, draft.get("panel_message_id"),
            "❌ مبلغ رو درست بفرست، برای مثال: \u200f5000000، \u200f10م، \u200f10m، \u200f10b\n"
            "دوباره در جواب همین پنل بفرست 👇", _setup_keyboard(draft))
        return True
    if amount < settings.min_entry:
        await _edit_reply_panel(update, context, draft.get("panel_message_id"),
            f"{_min_entry_text()}\nیه مبلغ بالاتر در جواب همین پنل بفرست 👇",
            _setup_keyboard(draft))
        return True
    draft["entry"] = amount
    draft["awaiting"] = None
    await rds.save_setup(chat_id, user_id, draft)
    await _edit_setup(context, chat_id, draft)
    await _maybe_create_table(update, context, user, draft)
    return True


async def qamar_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """`قمار` / `کازینو` (menu), `<trigger> <amount>` and
    `<trigger> همه` (2-player shortcut). Both triggers behave
    exactly alike (Saeed, 2026-12-11 ~23:48 Tehran)."""
    user = await _ensure_user(update)
    if user is None or update.message is None:
        return
    msg = update.message
    text = msg.text.strip()
    parts = text.split()
    if len(parts) == 1:
        # Entry panel first (Saeed 2026-12-17 screenshot): one
        # «🎮 همه بازی‌ها» button; the full game menu appears in
        # this same panel when it is tapped (menu:all).
        await msg.reply_text(
            services.ENTRY_TEXT, reply_markup=_entry_keyboard(),
            entities=_ents(services.ENTRY_TEXT))
        return
    chat_id = update.effective_chat.id
    user_id = int(user["telegram_id"])
    arg = _norm_digits(parts[1])
    if arg in ("همه", "all"):
        amount = int(user["balance"])
    else:
        amount = _parse_coin_amount(parts[1])
        if amount is None:
            await msg.reply_text(
                "❌ مبلغ رو درست بفرست، برای مثال: \u200f`قمار 5000000`، \u200f`قمار 10م`، \u200f`قمار 10m`، \u200f`قمار 10b`", entities=_ents("❌ مبلغ رو درست بفرست، برای مثال: \u200f`قمار 5000000`، \u200f`قمار 10م`، \u200f`قمار 10m`، \u200f`قمار 10b`"))
            return
    if amount < settings.min_entry:
        await msg.reply_text(
            f"{_min_entry_text()}\nموجودی شما: 💰 {fmt(int(user['balance']))}", entities=_ents(f"{_min_entry_text()}\nموجودی شما: 💰 {fmt(int(user['balance']))}"))
        return
    try:
        table = await db.create_table(chat_id, user_id, "2", amount)
    except ValueError as exc:
        if str(exc) == "already_at_table":
            await msg.reply_text(ALREADY_AT_TABLE_TEXT,
                                 entities=_ents(ALREADY_AT_TABLE_TEXT))
        elif str(exc) == "below_min_entry":
            await msg.reply_text(_min_entry_text(), entities=_ents(_min_entry_text()))
        else:
            text = _insufficient_text(int(user["balance"]))
            await msg.reply_text(text, reply_markup=_charge_keyboard(),
                                 entities=_ents(text))
        return
    await _send_table(update, context, table)


# --- callbacks -----------------------------------------------------------------

async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None or update.effective_user is None:
        return
    data = query.data or ""
    # Admin-panel buttons use the admin gate, not the player
    # gate. Private chat is owner-only, so a non-owner admin's
    # presses there get a silent dismiss.
    if data.startswith("admin:"):
        if not await _admin_allowed(update):
            await query.answer()
            return
    elif data.startswith("lb:"):
        # Leaderboard buttons use the leaderboard gate, not the
        # player gate: private is owner-only, group members in
        # the allowed group can press them there.
        if not await _leaderboard_allowed(update):
            await query.answer()
            return
    elif not await _player_allowed(update):
        return
    user = await _ensure_user(update)
    chat_id = update.effective_chat.id
    user_id = int(user["telegram_id"])

    if data == "noop":
        await query.answer()
        return

    if await _rate_limited(user_id, f"cb:{data}",
                           _callback_rate_seconds(data)):
        await query.answer("⏳ یه لحظه صبر کن...")
        return

    # --- admin panel ---
    if data.startswith("admin:"):
        await _on_admin_callback(update, context, query, data)
        return

    # --- maintenance: game/bank buttons stop for everyone but admins ---
    if await _maintenance_blocked(update):
        await query.answer("بات در حال تعمیر است.", show_alert=True)
        return

    # --- banned: no game/bank buttons for banned users (admin
    # callbacks already returned above, so banned admins keep the panel) ---
    if await db.is_banned(user_id):
        await query.answer(BANNED_TEXT, show_alert=True)
        return

    # --- leaderboard (banned / maintenance already checked above) ---
    if data.startswith("lb:"):
        await _on_leaderboard_callback(update, context, query, data)
        return

    if data == "menu:all":
        # «🎮 همه بازی‌ها» on the entry panel: edit the SAME panel
        # into the full menu — every game plus private table,
        # bank, history, profile and rules (Saeed 2026-12-17:
        # «وقتی بزنه رو دکمه زیر بقیه بازی ها و چیزا واسش بیان»).
        await query.answer()
        await query.edit_message_text(
            services.MENU_TEXT, reply_markup=_menu_keyboard(),
            entities=_ents(services.MENU_TEXT))
        return

    if data == "rules:show":
        # قوانین کازینو in the same panel (Saeed, 2026-12-14
        # ~22:32 Tehran: «یه بخشم تو پنل اضافی بزار قوانین کازینو
        # تک به تک ریز قوانین رو بنویس»).
        await query.answer()
        await query.edit_message_text(
            services.RULES_TEXT,
            reply_markup=InlineKeyboardMarkup(
                [[_btn("⬅️ برگرد", "prof:back", style="danger")]]),
            entities=_ents(services.RULES_TEXT))
        return

    if data == "private:open":
        # Password entry is in the GROUP (Saeed 2026-12-18
        # msg 2351, reverting PV-only): reply to THIS panel with
        # «10m 1900 دارت»; the table edits this same panel.
        await query.answer()
        ptext = ("🔒 میز خصوصی با رمز\n\n"
                 "همین‌جا توی گروه، در جواب همین پنل بفرست:\n"
                 "\u200f10m 1900 دارت\n"
                 "یعنی 10m مبلغه، 1900 رمزه و دارت اسم بازیه.\n"
                 "بازی‌ها: گردونه شانس، تاس، بولینگ، بسکتبال، دارت، شیر یا خط، پنالتی\n"
                 "مبلغ این‌جوری هم می‌شه، برای مثال: \u200f10م، \u200f10m، \u200f10b، \u200f10000000\n"
                 f"حداقل مبلغ: {fmt(settings.min_entry)} میوپوینت")
        await query.edit_message_text(
            ptext,
            reply_markup=InlineKeyboardMarkup(
                [[_btn("⬅️ برگرد", "prof:back", style="danger")]]),
            entities=_ents(ptext))
        await rds.get_redis().set(
            f"private_setup:{user_id}",
            json.dumps({"group_chat_id": chat_id,
                        "panel_message_id": query.message.message_id,
                        "pv_message_id": None}),
            ex=settings.table_ttl_seconds)
        return

    # --- bank ---
    if data == "bank:copy":
        # Legacy panels only: new panels use a real copy_text button
        # (_copy_btn, Saeed 2026-12-14) that copies in one tap and
        # never reaches this callback. Old already-sent panels still
        # land here, so keep the alert + number message for them.
        await query.answer(
            f"شماره حساب واسطه:\n{settings.bank_account_number}", show_alert=True
        )
        return

    if data == "bank:deposit":
        await query.answer()
        # Leaving the withdraw screen: clear its prompt state so a
        # reply to this (same, edited) panel is never treated as
        # a withdraw amount (Saeed, 2026-12-18).
        await rds.get_redis().delete(
            f"bank_withdraw:{chat_id}:{user_id}")
        guide = services.deposit_guide_text()
        await query.edit_message_text(
            guide, reply_markup=InlineKeyboardMarkup([
                [_copy_btn("کپی شماره حساب واسطه", settings.bank_account_number, style="success")],
                [_btn("⬅️ برگرد", "bank:open", style="danger")],
            ]),
            entities=_ents(guide, code=(settings.bank_account_number,)))
        return

    if data == "bank:withdraw":
        # Same panel edits into the withdraw prompt (Saeed,
        # 2026-12-14 ~22:22 Tehran: «برای برداشت از بانک پنل جدا
        # باز میکنه») — never a separate message. The amount reply
        # targets this same panel message id.
        await query.answer()
        fee = await db.get_withdraw_fee()
        # Layout from Saeed's 2026-12-17 photo («اینم قسمت برداشت رو
        # اینطوری کن»): مقصد / موجودی قابل برداشت / حداقل / prompt,
        # red full-width «بازگشت». Account shown in bot text per his
        # 2026-12-17 bank-panel decision.
        wtext = services.withdraw_text(
            user.get("bank_account"), int(user["balance"]), fee)
        code = (str(user["bank_account"]),) if user.get("bank_account") else ()
        await query.edit_message_text(
            wtext,
            reply_markup=InlineKeyboardMarkup(
                [[_btn("بازگشت", "bank:open", style="danger")]]),
            entities=_ents(wtext, code=code))
        await rds.get_redis().set(
            f"bank_withdraw:{chat_id}:{user_id}",
            json.dumps({"panel_message_id": query.message.message_id}),
            ex=settings.table_ttl_seconds,
        )
        return

    if data == "bank:change_account":
        # Leaving the withdraw screen: clear its prompt state so a
        # reply to this (same, edited) panel is never treated as
        # a withdraw amount (Saeed, 2026-12-18).
        await rds.get_redis().delete(
            f"bank_withdraw:{chat_id}:{user_id}")
        # Screenshot 2026-12-12 ~09:18: «راهنمای تغییر حساب بانک
        # میویی» panel with a red «بازگشت» button. The number is
        # never typed by hand and never shown — it is read off the
        # «بانک میویی» panel when the player replies «ثبت حساب» etc.
        await query.answer()
        await query.edit_message_text(
            services.CHANGE_ACCOUNT_GUIDE_TEXT,
            reply_markup=InlineKeyboardMarkup(
                [[_btn("بازگشت", "bank:guide_back", style="danger")]]),
        entities=_ents(services.CHANGE_ACCOUNT_GUIDE_TEXT))
        return

    if data in ("bank:open", "bank:guide_back"):
        # Leaving the withdraw screen: clear its prompt state so a
        # reply to this (same, edited) panel is never treated as
        # a withdraw amount (Saeed, 2026-12-18).
        await rds.get_redis().delete(
            f"bank_withdraw:{chat_id}:{user_id}")
        # bank:open is the «🏦 بانک» button inside the قمار panel
        # itself (Saeed 2026-12-14 ~19:43: «بانک رو هم تو همین پنل
        # قمار بزار نیاز نداشته جدید باز کنم») — same panel edits
        # into the bank, «⬅️ برگرد» edits back to the menu.
        await query.answer()
        btext = services.bank_text(user.get("bank_account"), int(user["balance"]))
        code = (str(user["bank_account"]),) if user.get("bank_account") else ()
        await query.edit_message_text(
            btext, reply_markup=_bank_keyboard(),
            entities=_ents(btext, code=code))
        return

    if data == "bank:back":
        # Leaving the withdraw screen: clear its prompt state so a
        # reply to this (same, edited) panel is never treated as
        # a withdraw amount (Saeed, 2026-12-18).
        await rds.get_redis().delete(
            f"bank_withdraw:{chat_id}:{user_id}")
        await query.edit_message_text(
            services.MENU_TEXT, reply_markup=_menu_keyboard()
        , entities=_ents(services.MENU_TEXT))
        await query.answer()
        return

    # --- profile / history / ticket / mini games ---
    if data.startswith("prof:") or data.startswith("game:"):
        # Amount buttons answer for themselves (error = alert).
        if ":amt:" not in data:
            await query.answer()
        if data == "prof:show":
            # Same panel (Saeed 2026-12-14 ~20:53: «چرا واسه باز
            # کردن پروفایل پنل جدید باز کرد») — profile edits the
            # menu panel itself like bank does, never a new message.
            stats = await db.profile_stats(user_id)
            text = services.profile_text(stats)
            await query.edit_message_text(
                text, reply_markup=_profile_keyboard(),
                entities=_ents(text))
        elif data == "prof:back":
            await query.edit_message_text(
                services.MENU_TEXT, reply_markup=_menu_keyboard(),
                entities=_ents(services.MENU_TEXT))
        elif data in ("prof:history", "prof:bank_history"):
            rows = await db.user_history(user_id, bank_only=data == "prof:bank_history")
            text = services.history_text(rows, bank_only=data == "prof:bank_history")
            await query.edit_message_text(
                text, entities=_ents(text),
                reply_markup=InlineKeyboardMarkup(
                    [[_btn("⬅️ برگرد", "prof:show", style="danger")]]))
        elif data == "prof:ticket":
            text = ("تیکت پشتیبانی 🪙\n➖➖➖➖➖➖➖➖➖➖\n"
                    "مشکلت رو در جواب همین پیام بنویس و بفرست؛ ادمین جواب می‌ده.")
            await query.edit_message_text(
                text, entities=_ents(text),
                reply_markup=InlineKeyboardMarkup(
                    [[_btn("⬅️ برگرد", "prof:show", style="danger")]]))
            await rds.get_redis().set(
                f"support_ticket:{chat_id}:{user_id}",
                json.dumps({"panel_message_id": query.message.message_id}),
                ex=settings.table_ttl_seconds)
        elif data.startswith("game:"):
            # Glass amount buttons (Saeed, 2026-12-14 ~21:00): the
            # panel used to only say «بنویس تاس 5000000», forcing a
            # typed command and a separate table message for every
            # game. Now the amount is picked right here and the
            # table edits THIS panel; typing «تاس 5000000» still
            # works too (mini_panel stash below).
            parts = data.split(":")
            game = parts[1] if len(parts) > 1 else ""
            if game not in MINI_GAMES:
                return
            panel_id = query.message.message_id
            if len(parts) == 2:
                # Open the game panel (coin: side first).
                await rds.get_redis().set(
                    f"mini_panel:{chat_id}:{user_id}",
                    json.dumps({"game": game,
                                "panel_message_id": panel_id}),
                    ex=settings.table_ttl_seconds)
                text = _mini_game_text(game)
                if game == "coin":
                    text = (f"{services.game_label(game)} 🪙\n"
                            "➖➖➖➖➖➖➖➖➖➖\n"
                            "اول شیر یا خط رو انتخاب کن 👇\n"
                            f"{MINI_GAMES[game][2]}")
                await query.edit_message_text(
                    text, entities=_ents(text),
                    reply_markup=_mini_game_keyboard(game))
            elif parts[2] == "side" and game == "coin" \
                    and len(parts) == 4 and parts[3] in ("shir", "khat"):
                coin_side = "شیر" if parts[3] == "shir" else "خط"
                text = _mini_game_text(game, coin_side)
                await query.edit_message_text(
                    text, entities=_ents(text),
                    reply_markup=_mini_game_keyboard(game, coin_side))
            elif parts[2] == "custom":
                coin_side = None
                if game == "coin":
                    if len(parts) != 4 or parts[3] not in ("shir", "khat"):
                        return
                    coin_side = "شیر" if parts[3] == "shir" else "خط"
                await rds.get_redis().set(
                    f"mini_amount:{chat_id}:{user_id}",
                    json.dumps({"game": game, "coin_side": coin_side,
                                "panel_message_id": panel_id}),
                    ex=settings.table_ttl_seconds)
                text = (f"{services.game_label(game)} 🪙\n"
                        "➖➖➖➖➖➖➖➖➖➖\n"
                        "مبلغ شرط رو در جواب همین پنل بفرست 👇\n"
                        "برای مثال: \u200f5000000، \u200f10م، \u200f10m، \u200f10b\n"
                        f"حداقل مبلغ شرط: {fmt(settings.min_entry)} "
                        "میوپوینت")
                await query.edit_message_text(
                    text, entities=_ents(text),
                    reply_markup=InlineKeyboardMarkup(
                        [[_btn("⬅️ برگرد", f"game:{game}",
                               style="danger")]]))
            elif parts[2] == "amt":
                coin_side = None
                amount_raw = ""
                if game == "coin":
                    if len(parts) == 5 and parts[3] in ("shir", "khat"):
                        coin_side = "شیر" if parts[3] == "shir" else "خط"
                        amount_raw = parts[4]
                elif len(parts) == 4:
                    amount_raw = parts[3]
                if not amount_raw.isdigit():
                    await query.answer("❌ انتخاب نامعتبر", show_alert=True)
                    return
                error = await _create_mini_table(
                    update, context, user, game, int(amount_raw),
                    panel_id, coin_side)
                if error:
                    await query.answer(error, show_alert=True)
                else:
                    await query.answer("✅ میز ساخته شد!")
        return

    # --- wheel setup ---
    if data == "wheel:open":
        draft = {"entry": None, "mode": None, "panel_message_id": query.message.message_id,
                 "awaiting": None}
        await rds.save_setup(chat_id, user_id, draft)
        await query.edit_message_text(
            services.setup_text(None, None, None), reply_markup=_setup_keyboard()
        , entities=_ents(services.setup_text(None, None, None)))
        await query.answer()
        return

    if data == "wheel:amount":
        draft = await rds.set_awaiting(chat_id, user_id, "amount")
        await _edit_setup(context, chat_id, draft or {})
        await query.answer("مبلغ رو با دکمه‌ها انتخاب کن 👇")
        return

    if data.startswith("wheel:amt:"):
        amount_raw = data.split(":")[-1]
        if not amount_raw.isdigit() \
                or int(amount_raw) < settings.min_entry:
            await query.answer("❌ انتخاب نامعتبر", show_alert=True)
            return
        draft = await rds.get_setup(chat_id, user_id) or {
            "entry": None, "mode": None,
            "panel_message_id": query.message.message_id,
            "awaiting": None,
        }
        draft["entry"] = int(amount_raw)
        draft["awaiting"] = None
        draft["panel_message_id"] = query.message.message_id
        await rds.save_setup(chat_id, user_id, draft)
        await _edit_setup(context, chat_id, draft)
        await query.answer(
            f"✅ مبلغ شرط: {fmt(int(amount_raw))} میوپوینت")
        await _maybe_create_table(update, context, user, draft)
        return

    if data == "wheel:custom":
        # Keep awaiting="amount": panel_reply() takes the amount
        # from a reply to this same panel.
        draft = await rds.set_awaiting(chat_id, user_id, "amount")
        await _edit_setup(context, chat_id, draft or {})
        await query.answer("مبلغ رو در جواب همین پنل بفرست 👇")
        return

    if data == "wheel:setup_back":
        draft = await rds.get_setup(chat_id, user_id) or {
            "entry": None, "mode": None,
            "panel_message_id": query.message.message_id,
            "awaiting": None,
        }
        draft["awaiting"] = None
        draft["panel_message_id"] = query.message.message_id
        await rds.save_setup(chat_id, user_id, draft)
        await _edit_setup(context, chat_id, draft)
        await query.answer()
        return

    if data == "wheel:count":
        draft = await rds.set_awaiting(chat_id, user_id, "count")
        await _edit_setup(context, chat_id, draft or {})
        await query.answer()
        return

    if data.startswith("wheel:count:"):
        mode = data.split(":")[-1]
        if mode not in ("2", "3", "2v2"):
            await query.answer("❌ انتخاب نامعتبر")
            return
        draft = await rds.get_setup(chat_id, user_id) or {
            "entry": None, "mode": None, "panel_message_id": query.message.message_id,
            "awaiting": None,
        }
        draft["mode"] = mode
        draft["awaiting"] = None
        draft["panel_message_id"] = query.message.message_id
        await rds.save_setup(chat_id, user_id, draft)
        await _edit_setup(context, chat_id, draft)
        await query.answer(f"✅ تعداد بازیکن: {services.mode_label(mode)}")
        # Fake an update-like object for _maybe_create_table's chat id.
        await _maybe_create_table(update, context, user, draft)
        return

    # --- join ---
    # NOTE: there is deliberately no "table:spin" callback. A spin is a
    # Telegram 🎰 dice message replying to the table message — see
    # on_slot_dice() below. A button could never reproduce Telegram's
    # server-side slot roll.
    if data.startswith("table:join:"):
        parts = data.split(":")
        team = int(parts[3]) if len(parts) > 3 and parts[3] in ("1", "2") else None
        await _on_join(update, context, user, parts[2], team)
        return
    if data.startswith("table:cancel:"):
        await _on_cancel(update, context, user, data.split(":")[-1])
        return

    await query.answer()


def _entity_kind(ent) -> str:
    return str(getattr(ent.type, "value", ent.type))


def _keyboard_without_icons(keyboard):
    """Same keyboard with button premium icons removed (style and
    copy_text kept). Used only as a degradation step: a bad
    icon_custom_emoji_id must not strip the panel TEXT stickers."""
    if keyboard is None:
        return None, False
    rows, changed = [], False
    for row in keyboard.inline_keyboard:
        new_row = []
        for btn in row:
            if getattr(btn, "icon_custom_emoji_id", None):
                changed = True
                data = btn.to_dict()
                data.pop("icon_custom_emoji_id", None)
                if isinstance(data.get("copy_text"), dict):
                    data["copy_text"] = CopyTextButton(
                        text=data["copy_text"].get("text", ""))
                new_row.append(InlineKeyboardButton(**data))
            else:
                new_row.append(btn)
        rows.append(new_row)
    return (InlineKeyboardMarkup(rows) if changed else keyboard), changed


def _log_stripped_custom_emoji(result, sent_entities, chat_id,
                               message_id, where: str) -> None:
    """Telegram silently replaces custom emoji with the plain
    fallback when the bot owner has no active Premium (Bot API:
    owner Premium or Fragment username required) — no error is
    raised, so the ONLY signal is the returned message carrying
    fewer custom_emoji entities than were sent. Log it loudly
    with both counts (Saeed 2026-12-22: «هیچ استیکری از میز
    پریمیوم نیست» with no error anywhere)."""
    sent = sum(1 for e in sent_entities
               if _entity_kind(e) == "custom_emoji")
    if not sent or result is None or isinstance(result, bool):
        return
    returned_ents = getattr(result, "entities", None)
    if returned_ents is None:
        return
    returned = sum(1 for e in returned_ents
                   if _entity_kind(e) == "custom_emoji")
    if returned < sent:
        log.warning(
            "telegram stripped custom emoji (%s) chat=%s "
            "message=%s sent=%d returned=%d — bot owner Premium "
            "inactive or custom_emoji_id not usable by this bot",
            where, chat_id, message_id, sent, returned)


async def _edit_panel(context: ContextTypes.DEFAULT_TYPE, chat_id: int,
                      message_id: int, text: str,
                      keyboard: InlineKeyboardMarkup | None = None) -> bool:
    """Edit a panel message in place. Returns False only when the
    edit really failed (panel deleted / too old) so the caller can
    fall back to a fresh message; «message is not modified» counts
    as success — the panel already shows exactly this.

    Degradation is stepwise and premium-preserving (Saeed
    2026-12-22 «ریدی توش که هیچ استیکری از میز پریمیوم نیست»):
    the previous fix still jumped straight to a plain
    entities=[] retry on any entity-ish error, so ONE bad
    button icon / mention / custom-emoji id stripped EVERY
    sticker on the table panel. Now each step drops only the
    suspect layer, and every failure logs the full Telegram
    error plus entity counts:
    1. all entities + keyboard as built;
    2. same entities, button icons removed;
    3. premium entities only (mentions/code dropped);
    4. premium only + no button icons;
    5. plain entities=[] + no icons — last resort only, so a
       recorded score is never hidden."""
    all_ents = _ents(text)
    premium_ents = [e for e in all_ents
                    if _entity_kind(e) == "custom_emoji"]
    no_icon_kb, had_icons = _keyboard_without_icons(keyboard)
    variants = [("full", all_ents, keyboard)]
    if had_icons:
        variants.append(("no-button-icons", all_ents, no_icon_kb))
    if len(premium_ents) != len(all_ents):
        variants.append(("premium-only", premium_ents, keyboard))
        if had_icons:
            variants.append(
                ("premium-only-no-icons", premium_ents, no_icon_kb))
    variants.append(("plain-last-resort", [], no_icon_kb))
    counts = {}
    for e in all_ents:
        counts[_entity_kind(e)] = counts.get(_entity_kind(e), 0) + 1
    retried_full = False
    idx = 0
    while idx < len(variants):
        name, ents, kb = variants[idx]
        idx += 1
        try:
            result = await context.bot.edit_message_text(
                chat_id=chat_id, message_id=message_id,
                text=text, reply_markup=kb, entities=ents)
        except Exception as exc:
            err = str(exc).lower().replace("\u2019", "'")
            if "not modified" in err:
                return True
            log.warning(
                "panel edit failed variant=%s chat=%s message=%s "
                "entities=%s button_icons=%s error=%r",
                name, chat_id, message_id, counts, had_icons, exc)
            if ("message to edit not found" in err
                    or "message can't be edited" in err
                    or "chat not found" in err):
                return False
            # Transient/flood: retry the SAME full variant once
            # before degrading anything.
            if (name == "full" and not retried_full
                    and "entity" not in err
                    and "custom emoji" not in err
                    and "button" not in err
                    and "can't parse" not in err):
                retried_full = True
                idx -= 1
            continue
        if name != "full":
            log.warning(
                "panel edit recovered variant=%s chat=%s "
                "message=%s", name, chat_id, message_id)
        _log_stripped_custom_emoji(result, ents, chat_id,
                                   message_id, f"edit:{name}")
        return True
    return False

def _table_keyboard(table: dict) -> InlineKeyboardMarkup:
    """Join/cancel buttons. 2v2 joiners CHOOSE their team (2026-12-14):
    two join buttons, team 1 (creator's team) or team 2."""
    if table.get("mode") == "2v2":
        rows = [[
            _btn("🔥 تیم 1", f"table:join:{table['id']}:1", style="success", emoji="fire"),
            _btn("🔥 تیم 2", f"table:join:{table['id']}:2", style="primary", emoji="fire"),
        ]]
    else:
        rows = [[_btn("🔥 پیوستن به میز قمار", f"table:join:{table['id']}",
                      style="success", emoji="fire")]]
    rows.append([_btn("⛔ بستن میز", f"table:cancel:{table['id']}", style="danger")])
    return InlineKeyboardMarkup(rows)


def _playing_table_keyboard(table: dict) -> InlineKeyboardMarkup:
    """Buttons under a STARTED table (players joined, status playing).

    Saeed 2026-12-18 msg 2394: «وقتی میز قمار شروع میشه و بازیکن ها
    عضو شدن تو میز ی دکمه پایین میز براشون بیاد کپی ایموجی 🎰 ...
    برای هر بازی ایموجی خودش رو دکمه پایین بیاد و برای بازیکن ها
    وقتی کپی میکنن ایموجی ساده براشون بیاد تو کلیپ بردشون ولی رو
    دکمه پریمیوم باشه». So the button shows the game's PREMIUM emoji
    as its icon (concept names match the game keys: wheel/dice/
    bowling/basketball/dart) while copy_text carries only the PLAIN
    unicode game emoji — one tap puts 🎰/🎲/🎳/🏀/🎯 on the player's
    clipboard to paste as the reply throw. The label itself carries
    no plain emoji, so nothing renders non-premium on the button.
    Coin has no throw emoji (auto-flip), so it gets no copy button.
    «بستن میز» stays: creator may still cancel until first throw.
    """
    rows = []
    game = table.get("game") or "wheel"
    plain = services.GAME_EMOJI.get(game)
    if plain:
        rows.append([_copy_btn("کپی ایموجی", plain, style="success",
                               emoji=game)])
    rows.append([_btn("⛔ بستن میز", f"table:cancel:{table['id']}",
                      style="danger")])
    return InlineKeyboardMarkup(rows)


async def _send_table(update: Update, context: ContextTypes.DEFAULT_TYPE, table: dict) -> None:
    """Show the table — in the SAME panel it was set up in.

    Saeed 2026-12-14: «وقتی میز قمار میچینن یه پنل جدید باز میشه
    میخام تو همون پنل باز بشه میز قمار و وقتی برنده مشخص میشه کلا
    تو همون پنل باشه». So when the table came from a setup/menu
    panel (panel_message_id), that panel is EDITED into the table
    and becomes the table message — join, scores and the winner
    then all edit that one message. Only a table typed directly
    (`قمار 5000000`, `تاس 5000000`) with no panel gets a fresh
    message, which is then its panel for the rest of the game.
    """
    text = await services.table_text(table)
    keyboard = _table_keyboard(table)
    panel_id = table.get("panel_message_id")
    if panel_id and await _edit_panel(
            context, table["chat_id"], int(panel_id), text, keyboard):
        await db.set_table_message(table["id"], int(panel_id))
        table["table_message_id"] = int(panel_id)
        await _announce_big_table(context, table)
        return
    ents = _ents(text)
    msg = await context.bot.send_message(
        chat_id=table["chat_id"], text=text, reply_markup=keyboard,
        entities=ents,
    )
    _log_stripped_custom_emoji(msg, ents, table["chat_id"],
                               msg.message_id, "send-table")
    await db.set_table_message(table["id"], msg.message_id)
    table["table_message_id"] = msg.message_id
    await _announce_big_table(context, table)


async def _refresh_table(context: ContextTypes.DEFAULT_TYPE, table: dict,
                         extra_text: str | None = None) -> bool:
    if not table.get("table_message_id"):
        return False
    keyboard = None
    if table["status"] == "open":
        keyboard = _table_keyboard(table)
    elif table["status"] == "playing":
        # No spin button: the spin IS replying to this message with
        # the game emoji. «کپی ایموجی» (premium icon, plain emoji to
        # clipboard, Saeed 2026-12-18 msg 2394) + «بستن میز» (creator
        # may still cancel until first throw, 2026-12-14).
        keyboard = _playing_table_keyboard(table)
    if extra_text:
        # Finished result REPLACES the whole main panel (Saeed
        # 2026-12-18 msg 2285 forwarded a bowling tie showing the
        # old «میز بولینگ تمام شد» table above a divider and the
        # result below — duplicated). Only result_text stays:
        # «قمار ( بولینگ ) با موفقیت به اتمام رسید🎳» + details.
        ttext = extra_text
    else:
        ttext = await services.table_text(table)
    return await _edit_panel(context, table["chat_id"],
                             int(table["table_message_id"]), ttext, keyboard)


async def _on_join(update: Update, context: ContextTypes.DEFAULT_TYPE,
                   user: dict, table_id: str, team: int | None = None) -> None:
    query = update.callback_query
    user_id = int(user["telegram_id"])
    _pw = await rds.get_redis().get(f"table_pw:{table_id}")
    _tbl = await db.get_table(table_id) if _pw else None
    if _pw and _tbl and int(_tbl["creator_id"]) != user_id:
        # Join password in the GROUP (Saeed msg 2351): reply to
        # the table panel with the password.
        await rds.get_redis().set(
            f"table_join_pw:{user_id}",
            json.dumps({"table_id": table_id, "team": team,
                        "group_chat_id": _tbl["chat_id"],
                        "panel_message_id": _tbl.get("table_message_id"),
                        "pv_message_id": None, "attempts": 0}),
            ex=settings.table_ttl_seconds)
        await query.answer(
            "🔒 این میز خصوصیه؛ رمز رو توی گروه در جواب پنل میز بفرست.",
            show_alert=True)
        return
    async with rds.user_lock(user_id):
        ok, reason = await db.join_table(table_id, user_id, team)
    table = await db.get_table(table_id)
    if table is None:
        await query.answer("❌ این میز دیگه وجود نداره.", show_alert=True)
        return
    if not ok:
        messages = {
            "not_open": "❌ این میز دیگه باز نیست.",
            "expired": "⏰ مهلت این میز تموم شد.",
            "already_joined": "تو قبلاً تو این میزی!",
            "already_at_table": ALREADY_AT_TABLE_TEXT,
            "full": "❌ میز پر شده.",
            "insufficient_balance": "❌ موجودیت برای مبلغ شرط این میز کافی نیست.",
            "not_found": "❌ این میز پیدا نشد.",
            "need_team": "❌ اول تیمت رو انتخاب کن: تیم 1 یا تیم 2.",
            "team_full": "❌ این تیم پر شده؛ اون یکی تیم رو انتخاب کن.",
        }
        await query.answer(messages.get(reason, "❌ نمی‌تونی جوین بشی."), show_alert=True)
        if reason == "insufficient_balance":
            # Direct player notification in PV — editing the table
            # panel would clobber the table for everyone.
            text = _insufficient_text(int(user["balance"]))
            try:
                await context.bot.send_message(
                    chat_id=user_id, text=text,
                    reply_markup=_charge_keyboard(), entities=_ents(text))
            except Exception:
                pass
        return
    await query.answer("✅ به میز پیوستی!")
    # If the table just filled up, the game starts — announced by
    # editing the same panel (table_text's «playing» line says how
    # to throw), never a new message (Saeed 2026-12-14).
    table = await db.get_table(table_id)
    await _refresh_table(context, table)
    if table["status"] == "playing" and (table.get("game") or "wheel") == "coin":
        await _flip_coin(context, table)


async def _flip_coin(context: ContextTypes.DEFAULT_TYPE, table: dict) -> None:
    """Coin flip: table just filled — flip with secrets, pay winner.

    Creator picked table.coin_side, joiner has the other side, so
    there is never a tie. Winner scores 1, loser 0, then the normal
    90/10 finish machinery pays out.
    """
    players = await db.get_players(table["id"])
    if len(players) != 2:
        return
    creator_side = table.get("coin_side") or "شیر"
    # Idempotent retry: if a previous flip already recorded scores
    # (e.g. the process died before announcing), reuse THAT result —
    # never flip a second coin over recorded scores.
    recorded = [p["rounds"][0].get("result") for p in players
                if p["rounds"] and isinstance(p["rounds"][0], dict)]
    result = recorded[0] if recorded and recorded[0] in ("شیر", "خط") \
        else secrets.choice(["شیر", "خط"])
    for i, p in enumerate(players):
        side = creator_side if i == 0 else (
            "خط" if creator_side == "شیر" else "شیر")
        won = side == result
        await db.set_player_score(
            table["id"], int(p["user_id"]), 1 if won else 0,
            {"game": "coin", "side": side, "result": result,
             "score": 1 if won else 0, "symbols_text": f"🪙 {result}"})
    # Coin result + winner land in the same panel (2026-12-14).
    players = await db.get_players(table["id"])
    await _finish_game(context, table, players,
                       note=f"🪙 سکه چرخید... اومد: {result}!")




async def on_slot_dice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """THE spin mechanic — reply to the table message with 🎰.

    Telegram delivers the slot result in ``message.dice``:
    ``dice.emoji == '🎰'``, ``dice.value`` in 1..64. The bot never
    generates a spin itself (that would be forgeable and would not
    match the reference bot, where the player visibly throws the
    slot machine in the group).
    Ignored silently unless: the dice is 🎰, it replies to an active
    ('playing') table message, and the sender is a player who has not
    spun yet.
    """
    msg = update.message
    if msg is None or msg.dice is None or update.effective_user is None:
        return
    # Every throw is logged on arrival (Saeed 2026-12-20: slot
    # spun, both players, no score, bot silent — with no log line
    # there was no way to tell whether the update even arrived).
    log.info("dice throw received: user=%s chat=%s emoji=%s "
             "value=%s reply_to=%s",
             update.effective_user.id,
             update.effective_chat.id if update.effective_chat else None,
             msg.dice.emoji, msg.dice.value,
             msg.reply_to_message.message_id
             if msg.reply_to_message else None)
    if _is_deposit_guide_reply(msg):
        log.info("dice not counted: deposit-guide reply user=%s",
                 update.effective_user.id)
        return  # throw at the deposit guide: total silence, no count
    if not await _player_allowed(update):
        log.info("dice not counted: chat not allowed user=%s chat=%s",
                 update.effective_user.id,
                 update.effective_chat.id
                 if update.effective_chat else None)
        return
    if getattr(msg, "forward_origin", None) is not None \
            or getattr(msg, "forward_from", None) is not None \
            or getattr(msg, "via_bot", None) is not None:
        log.info("dice not counted: forwarded/inline user=%s",
                 update.effective_user.id)
        return  # a forwarded/inline dice keeps its old value — not a throw
    if msg.dice.emoji not in services.GAME_EMOJI.values():
        log.info("dice not counted: emoji %s is not a game emoji "
                 "user=%s", msg.dice.emoji, update.effective_user.id)
        return
    # Banned users cannot spin.
    if await db.is_banned(int(update.effective_user.id)):
        await msg.reply_text(BANNED_TEXT, entities=_ents(BANNED_TEXT))
        return
    # Maintenance mode: no spins for anyone but admins.
    if await _maintenance_blocked(update):
        await msg.reply_text(MAINTENANCE_TEXT, entities=_ents(MAINTENANCE_TEXT))
        return
    user = await _ensure_user(update)
    user_id = int(user["telegram_id"])
    chat_id = update.effective_chat.id
    # Pick the table this throw belongs to (Saeed 2026-12-18
    # ~19:54 «یبار برای همیشه درستش کن که اینطوری گیر نکنه اسلات
    # ریپ میزنیم روشون ولی جواب نمیده»): the replied-to panel
    # first, then the thrower's other playing tables. A throw is
    # NEVER dropped just because the replied panel is an old/
    # finished table, a table the thrower already threw on, or a
    # second simultaneous table exists — it lands on the first
    # playing table (matching game emoji) where this player still
    # owes a throw. The dice value is Telegram-generated and
    # record_spin/set_player_score enforce one throw per table, so
    # this cannot be forged or double-counted.
    matched = None
    if msg.reply_to_message is not None:
        matched = await db.get_table_by_message(
            chat_id, msg.reply_to_message.message_id)
    mine = [t for t in await db.get_playing_tables_for_user(
                chat_id, user_id)
            if services.GAME_EMOJI.get(t.get("game") or "wheel")
            == msg.dice.emoji]
    candidates = ([matched] if matched is not None else []) + [
        t for t in mine
        if matched is None or t["id"] != matched["id"]]
    table = None
    players = []
    me = None
    for cand in candidates:
        if cand["status"] != "playing":
            continue
        if services.GAME_EMOJI.get(cand.get("game") or "wheel") \
                != msg.dice.emoji:
            continue
        cand_players = await db.get_players(cand["id"])
        cand_me = next((pl for pl in cand_players
                        if int(pl["user_id"]) == user_id), None)
        if cand_me is None \
                or len(cand_me["rounds"]) >= ROUNDS_PER_PLAYER:
            continue
        table, players, me = cand, cand_players, cand_me
        break
    if table is None:
        log.info("dice not counted: user %s emoji %s matched=%s "
                 "candidates=%d", user_id, msg.dice.emoji,
                 matched["id"] if matched else None, len(candidates))
        # Never silent on a throw: say exactly why it did not count.
        if matched is not None:
            m_players = await db.get_players(matched["id"])
            m_me = next((pl for pl in m_players
                         if int(pl["user_id"]) == user_id), None)
            m_game = matched.get("game") or "wheel"
            if m_me is None:
                text = "⚠️ تو بازیکن این میز نیستی؛ پرتابت حساب نشد."
            elif matched["status"] != "playing":
                text = ("⏰ این میز دیگه در حال بازی نیست؛ "
                        "پرتابت حساب نشد.")
            elif services.GAME_EMOJI.get(m_game) != msg.dice.emoji:
                emoji = services.GAME_EMOJI.get(m_game, "🎰")
                text = (f"این میز {emoji} می‌خواد، نه "
                        f"{msg.dice.emoji}؛ پرتابت حساب نشد.")
            else:
                emoji = services.GAME_EMOJI.get(m_game, "🎰")
                text = f"تو قبلاً بازی کردی! {emoji}"
            await msg.reply_text(text, entities=_ents(text))
        elif msg.reply_to_message is not None \
                and msg.reply_to_message.from_user is not None \
                and msg.reply_to_message.from_user.is_bot:
            text = ("⚠️ پرتابت حساب نشد؛ میز فعالی که توش بازیکن "
                    "باشی پیدا نکردم. اگه میزت تموم/منقضی شده "
                    "مبلغت برمی‌گرده، وگرنه روی خود پنل میز "
                    "ریپلای کن و دوباره بفرست.")
            await msg.reply_text(text, entities=_ents(text))
        return
    game = table.get("game") or "wheel"
    table_id = table["id"]
    if game != "wheel":
        # Telegram dice value is the score (🎲/🎯/🎳 1-6, 🏀 1-5).
        value = int(msg.dice.value)
        emoji = services.GAME_EMOJI[game]
        score = value
        symbols_text = f"{emoji} {value}"
        async with rds.user_lock(user_id):
            recorded = await db.set_player_score(
                table_id, user_id, score,
                {"game": game, "value": value, "score": score,
                 "symbols_text": symbols_text})
        if not recorded:
            await msg.reply_text(f"تو قبلاً بازی کردی! {emoji}",
                                 entities=_ents(f"تو قبلاً بازی کردی! {emoji}"))
            return
    else:
        async with rds.user_lock(user_id):
            updated = await services.play_one_spin(table_id, user_id, int(msg.dice.value))
        if updated is None:
            text = "تو قبلاً بازی کردی! 🎰"
            await msg.reply_text(text, entities=_ents(text))
            return
    # No separate score message (Saeed 2026-12-14): the score shows
    # by editing the table panel itself; when the last player has
    # thrown, the winner announcement edits that same panel too.
    table = await db.get_table(table_id)
    players = await db.get_players(table_id)
    if services.all_spins_done(players):
        await _finish_game(context, table, players)
    elif not await _refresh_table(context, table):
        # Score IS recorded; only the panel edit failed. Say so in
        # a fresh message instead of looking unrecorded/silent.
        text = (f"✅ امتیازت ثبت شد: {msg.dice.emoji} "
                f"{int(msg.dice.value)}")
        try:
            await msg.reply_text(text, entities=_ents(text))
        except Exception:
            log.exception("score fallback message failed table=%s",
                          table_id)


async def on_slot_sticker(update: Update,
                          context: ContextTypes.DEFAULT_TYPE) -> None:
    """A game STICKER replying to a table panel is not a throw.

    Stickers carry no Telegram dice value, so they can never
    count (a winning sticker could be resent). Warn instead of
    silence (Saeed 2026-12-20) — only on a reply to a bot panel,
    so ordinary sticker chatter in the group stays untouched."""
    msg = update.message
    if msg is None or msg.sticker is None \
            or update.effective_user is None:
        return
    if (msg.sticker.emoji or "") not in services.GAME_EMOJI.values():
        return
    rep = msg.reply_to_message
    if rep is None or rep.from_user is None or not rep.from_user.is_bot:
        return
    if _is_deposit_guide_reply(msg):
        return
    if not await _player_allowed(update):
        return
    log.info("sticker throw rejected: user=%s emoji=%s",
             update.effective_user.id, msg.sticker.emoji)
    text = ("⚠️ این استیکره، پرتاب واقعی نیست و حساب نشد. "
            "دکمه «کپی ایموجی» زیر میز رو بزن، بعد روی همین پنل "
            "ریپلای کن و ایموجی ساده رو تنها بفرست تا اسلات "
            "واقعی بچرخه.")
    await msg.reply_text(text, entities=_ents(text))


async def _announce_result(context: ContextTypes.DEFAULT_TYPE,
                           table: dict, text: str) -> None:
    """Finished result edits the SAME main table panel (Saeed
    2026-12-18 ~16:34: «تو همون پنل اصلی بیاد نه وقتی تموم شد
    قمار پنل جدید بفرستی» — reversing the 2026-12-17 new-message
    behaviour). Layout in services.result_text. A fresh message is
    only a last resort if the panel itself is gone/uneditable, so
    the result is never silently lost."""
    fresh = await db.get_table(table["id"]) or table
    if await _refresh_table(context, fresh, extra_text=text):
        return
    ents = _ents(text)
    try:
        msg = await context.bot.send_message(
            chat_id=table["chat_id"], text=text, entities=ents)
        _log_stripped_custom_emoji(msg, ents, table["chat_id"],
                                   msg.message_id, "announce-result")
    except Exception as exc:
        log.warning("result fresh send failed chat=%s error=%r",
                    table["chat_id"], exc)


async def _finish_game(context: ContextTypes.DEFAULT_TYPE, table: dict,
                       players: list[dict], note: str | None = None) -> None:
    """Pay the winner(s) 90% of the pot (10% commission) and announce
    the result by editing the same table panel (Saeed 2026-12-18;
    layout in services.result_text).

    Winner = highest slot score (dice value 1-64). Tie: NO sudden
    death, NO re-spin — the entry amount is refunded to every
    player (Saeed, 2026-12-11 12:36 Tehran).
    """
    from .wheel import decide_winner
    winners = decide_winner(players, table["mode"])
    is_full_tie = table["mode"] == "2v2" and len(winners) == len(players)

    if (len(winners) > 1 and table["mode"] != "2v2") or is_full_tie:
        refunded = await db.refund_table_atomic(
            table["id"], "finished", ("playing",))
        if refunded is None:
            return  # already refunded/finished by a concurrent caller
        all_names = await services._names(
            [int(p["user_id"]) for p in players])
        await _announce_result(
            context, table,
            services.result_text(table, players, all_names, [], 0, 0,
                                 note=note))
        return
    finished = await services.finish_table(table)
    if finished is None:
        return  # already paid by a concurrent caller — never pay twice
    winners, amount_each, commission = finished
    all_names = await services._names([int(p["user_id"]) for p in players])
    await _announce_result(
        context, table,
        services.result_text(
            table, players, all_names,
            [int(w["user_id"]) for w in winners],
            amount_each, commission, note=note))

async def _on_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE,
                     user: dict, table_id: str) -> None:
    query = update.callback_query
    table = await db.get_table(table_id)
    if table is None:
        await query.answer("❌ این میز دیگه وجود نداره.", show_alert=True)
        return
    if int(table["creator_id"]) != int(user["telegram_id"]):
        await query.answer("❌ فقط سازنده میز می‌تونه لغوش کنه.", show_alert=True)
        return
    if table["status"] in ("finished", "expired", "cancelled"):
        await query.answer("❌ این میز دیگه بسته شده.", show_alert=True)
        return
    # 'open', or 'playing' before anyone threw: cancel + refund all.
    refunded = await db.cancel_table_if_no_throws(table_id)
    if refunded is None:
        await query.answer(
            "❌ بازی شروع شده و پرتاب انجام شده، دیگه نمی‌شه لغو کرد.",
            show_alert=True)
        return
    try:
        await context.bot.edit_message_text(
            chat_id=table["chat_id"], message_id=table["table_message_id"],
            text="این میز بسته شد و مبلغ شرط همه برگشت.",
        entities=_ents("این میز بسته شد و مبلغ شرط همه برگشت."))
    except Exception:
        pass
    await query.answer("میز لغو شد، ورودی برگشت.")



# --- میز خصوصی با رمز (Saeed, 2026-12-14) -------------------------------
# Password in Redis (table_pw:{id}, table TTL). Creation AND join
# passwords are entered in the GROUP (Saeed 2026-12-18 msg 2351,
# reverting the audit's PV-only move): reply to the panel, or
# type the command directly in the group. Correct password joins
# via the normal join_table (deducts then, never before); wrong
# guesses stay capped at 5 per user+table.

async def _pv_reply(update, context, state: dict, text: str,
                    keyboard=None) -> None:
    """Reply threaded to the player's group message (private-table
    errors); edits a stored panel in place when there is one."""
    pv_id = state.get("pv_message_id")
    if pv_id and await _edit_panel(
            context, int(update.effective_user.id), int(pv_id),
            text, keyboard):
        return
    await update.message.reply_text(
        text, reply_markup=keyboard, entities=_ents(text))


async def _private_group_typed(update, context, text: str) -> bool:
    """Private-table command typed IN THE GROUP (Saeed msg 2351):
    «10m 1900 دارت» or «میز خصوصی 10m 1900 دارت» creates the table
    right there — no PV detour."""
    msg = update.message
    user = await _ensure_user(update)
    if user is None or msg is None:
        return True
    user_id = int(user["telegram_id"])
    reply = msg.reply_to_message
    await rds.get_redis().set(
        f"private_setup:{user_id}",
        json.dumps({"group_chat_id": msg.chat_id,
                    "panel_message_id": (reply.message_id
                                         if reply is not None
                                         and reply.from_user is not None
                                         and reply.from_user.is_bot
                                         else None),
                    "pv_message_id": None}),
        ex=settings.table_ttl_seconds)
    return await _private_setup_reply(update, context,
                                      text_override=text, force=True)


async def _private_table_cmd(update, context, text: str) -> bool:
    parts = text.split()
    if len(parts) < 2 or parts[0] != "میز" or parts[1] != "خصوصی":
        return False
    if len(parts) == 2:
        # Bare «میز خصوصی»: guide in the group, reply creates.
        user = await _ensure_user(update)
        if user is None or update.message is None:
            return True
        note = ("🔒 میز خصوصی با رمز\n"
                "همین‌جا توی گروه بفرست: \u200f10m 1900 دارت\n"
                "یعنی 10m مبلغه، 1900 رمزه و دارت اسم بازیه.\n"
                "مبلغ کوتاه هم می‌شه، برای مثال: \u200f10م، \u200f10m، \u200f10b.")
        await update.message.reply_text(note, entities=_ents(note))
        return True
    return await _private_group_typed(
        update, context, " ".join(parts[2:]))


_PRIVATE_GAMES = {
    "گردونه شانس": "wheel", "چرخ شانس": "wheel",
    "چرخونه شانس": "wheel", "چرخ": "wheel",
    "قمار": "wheel", "تاس": "dice", "بولینگ": "bowling",
    "بسکتبال": "basketball", "دارت": "dart",
    "شیر یا خط": "coin", "شیر و خط": "coin",
    "پنالتی": "penalty", "فوتبال": "penalty",
}


async def _private_typed_cmd(update, context, text: str) -> bool:
    """«10m 1386 بولینگ» typed in the group creates the private
    table there (Saeed msg 2351)."""
    parts = text.strip().split()
    if len(parts) < 3 or _parse_coin_amount(parts[0]) is None:
        return False
    rest = " ".join(parts[2:])
    for name in sorted(_PRIVATE_GAMES, key=len, reverse=True):
        if rest == name or rest.startswith(name + " "):
            tail = rest[len(name):].strip()
            if tail and tail not in ("شیر", "خط"):
                return False
            return await _private_group_typed(update, context, text)
    return False


def _is_private_chat(update) -> bool:
    chat = update.effective_chat
    return chat is not None and getattr(chat, "type", None) == "private"


async def _private_setup_reply(update, context, text_override=None,
                               force=False) -> bool:
    """«10m 1900 دارت» in the GROUP -> private table there
    (Saeed msg 2351). Consumed only as a reply to the setup panel
    (or a direct typed command, force=True) so ordinary group
    chatter is never eaten; the table edits the panel it was
    opened from when there is one (same-panel rule)."""
    msg = update.message
    if msg is None or not msg.text or _is_private_chat(update):
        return False
    user = await _ensure_user(update)
    if user is None:
        return False
    user_id = int(user["telegram_id"])
    raw = await rds.get_redis().get(f"private_setup:{user_id}")
    if not raw:
        return False
    try:
        state = json.loads(raw)
    except ValueError:
        return False
    if not force:
        reply = msg.reply_to_message
        if (int(msg.chat_id) != int(state.get("group_chat_id") or 0)
                or reply is None
                or int(reply.message_id)
                != int(state.get("panel_message_id") or 0)):
            return False
    if await db.is_banned(user_id):
        await _pv_reply(update, context, state, BANNED_TEXT)
        return True
    parts = (text_override or msg.text).strip().split()
    game, coin_side = "wheel", None
    if len(parts) >= 3 and _parse_coin_amount(parts[0]) is not None:
        amount, password = _parse_coin_amount(parts[0]), parts[1]
        rest = " ".join(parts[2:])
        for name in sorted(_PRIVATE_GAMES, key=len, reverse=True):
            if rest == name or rest.startswith(name + " "):
                game = _PRIVATE_GAMES[name]
                tail = rest[len(name):].strip()
                if tail in ("شیر", "خط"):
                    coin_side = tail
                elif tail:
                    game = None
                break
        else:
            game = None
        if game is None:
            await _pv_reply(
                update, context, state,
                "این‌جوری بفرست: مبلغ رمز اسم بازی\n"
                "برای مثال: \u200f10m 1900 دارت (مبلغ کوتاه هم می‌شه، برای مثال: \u200f10م، \u200f10m، \u200f10b)\nدوباره همین‌جا بفرست 👇")
            return True
        if game == "coin" and coin_side is None:
            coin_side = "شیر"
    elif len(parts) == 2:
        password, amount = parts[0], _parse_coin_amount(parts[1])
    else:
        await _pv_reply(
            update, context, state,
            "این‌جوری بفرست: مبلغ رمز اسم بازی\n"
            "برای مثال: \u200f10m 1900 دارت (مبلغ کوتاه هم می‌شه، برای مثال: \u200f10م، \u200f10m، \u200f10b)\nدوباره همین‌جا بفرست 👇")
        return True
    if amount is None or amount < settings.min_entry:
        await _pv_reply(
            update, context, state,
            _min_entry_text() + "\nبرای مثال: \u200f10m 1900 دارت (مبلغ کوتاه، برای مثال: \u200f10م، \u200f10m، \u200f10b)\n"
            "دوباره همین‌جا بفرست 👇")
        return True
    group_chat_id = state.get("group_chat_id")
    if not group_chat_id or not _chat_is_allowed(group_chat_id):
        await rds.get_redis().delete(f"private_setup:{user_id}")
        await _pv_reply(update, context, state,
                        "❌ گروه میز پیدا نشد؛ از پنل گروه دوباره شروع کن.")
        return True
    try:
        table = await db.create_table(
            int(group_chat_id), user_id, "2", amount,
            panel_message_id=state.get("panel_message_id"),
            game=game, coin_side=coin_side)
    except ValueError as exc:
        if str(exc) == "already_at_table":
            await _pv_reply(update, context, state, ALREADY_AT_TABLE_TEXT)
        else:
            await _pv_reply(update, context, state,
                            _insufficient_text(int(user["balance"])),
                            _charge_keyboard())
        return True
    await rds.get_redis().delete(f"private_setup:{user_id}")
    await rds.get_redis().set(
        f"table_pw:{table['id']}", password,
        ex=settings.table_ttl_seconds + 60)
    await _send_table(update, context, table)
    return True


async def _private_password_reply(update, context) -> bool:
    """Join password in the GROUP (Saeed msg 2351), as a reply to
    the table panel, max 5 attempts per user+table."""
    msg = update.message
    if msg is None or not msg.text or _is_private_chat(update):
        return False
    user = await _ensure_user(update)
    if user is None:
        return False
    user_id = int(user["telegram_id"])
    raw = await rds.get_redis().get(f"table_join_pw:{user_id}")
    if not raw:
        return False
    try:
        state = json.loads(raw)
    except ValueError:
        return False
    reply = msg.reply_to_message
    if (int(msg.chat_id) != int(state.get("group_chat_id") or 0)
            or reply is None
            or int(reply.message_id)
            != int(state.get("panel_message_id") or 0)):
        return False
    if await db.is_banned(user_id):
        await _pv_reply(update, context, state, BANNED_TEXT)
        return True
    table_id = state.get("table_id")
    password = await rds.get_redis().get(f"table_pw:{table_id}")
    if not password or msg.text.strip() != password:
        # Per user+table counter in Redis, NOT in the join state:
        # re-tapping «پیوستن به میز قمار» must not reset the guess budget.
        tries_key = f"table_pw_tries:{table_id}:{user_id}"
        attempts = int(await rds.get_redis().incr(tries_key))
        await rds.get_redis().expire(
            tries_key, settings.table_ttl_seconds + 60)
        if attempts >= 5:
            await rds.get_redis().delete(f"table_join_pw:{user_id}")
            await _pv_reply(
                update, context, state,
                "❌ رمز اشتباهه و تلاش‌ها تموم شد؛ مبلغی کم نشد. "
                "از پنل میز دوباره «پیوستن به میز قمار» رو بزن.")
        else:
            await _pv_reply(
                update, context, state,
                f"❌ رمز اشتباهه؛ مبلغی از حسابت کم نشد. "
                f"({5 - attempts} تلاش دیگه داری)")
        return True
    await rds.get_redis().delete(f"table_join_pw:{user_id}")
    async with rds.user_lock(user_id):
        ok, reason = await db.join_table(table_id, user_id, state.get("team"))
    if not ok:
        if reason == "already_at_table":
            await _pv_reply(update, context, state, ALREADY_AT_TABLE_TEXT)
        elif reason == "insufficient_balance":
            await _pv_reply(update, context, state,
                            _insufficient_text(int(user["balance"])),
                            _charge_keyboard())
        else:
            await _pv_reply(
                update, context, state,
                "❌ نشد بشینی سر این میز؛ شاید پر شده یا مهلتش تموم شده.")
        return True
    table = await db.get_table(table_id)
    if table:
        await _refresh_table(context, table)
        if table["status"] == "playing" and \
                (table.get("game") or "wheel") == "coin":
            await _flip_coin(context, table)
    return True


_LINK_RE = re.compile(
    r"(https?://|www\.|t\.me/|telegram\.me/)",
    re.IGNORECASE)


def _allowed_telegram_link_re(
        username: str, allow_message_id: bool = False) -> re.Pattern:
    # A message link is /<username>/<numeric message id>. The
    # boundary after the optional id matters: /<username>/abc
    # and /<username>/123abc are not message links of ours.
    message_id = r"(?:/[0-9]+)?" if allow_message_id else ""
    return re.compile(
        r"(?<![A-Za-z0-9_.\-])"
        r"(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/"
        + re.escape(username)
        + message_id
        + r"/?(?=$|[\s?#.,;:!?)\]}>\"'،؛؟])"
        r"(?:\?[^\s]*)?(?:#[^\s]*)?",
        re.IGNORECASE)


def _has_disallowed_link(text: str, chat_username: str | None) -> bool:
    """True if text contains a link other than an allowed one.

    Saeed, 2026-12-22 04:08-04:10 Tehran: «یوزرنیم گروه خودمون
    مجازه که بفرستن تو گروه», «اگه به صورت لینک هم بود واسه
    گپ خودم بود تو گروه فرستادن پاک نشه», and «این هم مجاز
    باشه لینکش @Savakimiopoit», then corrected at 04:11:
    «نه پاک بشه، https://t.me/themiopoint این پاک نشه».
    At 04:13 he added message links of his own group:
    «لینک پیام های گپم رو مثلا ممبرا کپی میکنن میفرستن
    واسه کسی تو گروه اونا هم پاک نشن», and at 04:15
    message links of that channel too: «لینک پیام های
    چنلی که بهت دادم هم پاک نشه». The group's
    exemption is derived from the username of the chat the
    message arrived in; @themiopoint is the one named extra.
    For both, t.me/<username> and telegram.me/<username>
    are allowed with or without https://, www., a trailing
    slash, or query parameters. For both, a numeric
    message id may follow the username, as in
    t.me/<username>/123?comment=456. Any other link —
    including one mixed into the same message — still
    counts. A chat without a username keeps the previous
    behaviour for its own link."""
    allowed = [("themiopoint", True)]
    if chat_username and re.fullmatch(
            r"[A-Za-z][A-Za-z0-9_]{4,}", chat_username):
        allowed.append((chat_username, True))
    for username, allow_message_id in allowed:
        text = _allowed_telegram_link_re(
            username, allow_message_id).sub("", text)
    return bool(_LINK_RE.search(text))


async def _anti_spam(update, context) -> bool:
    """ضداسپم (Saeed, 2026-12-14; username/id and allowed-link
    boundary 2026-12-22): non-admin links in the allowed
    group are deleted with a brief warning. A plain @username
    or numeric id is not a link and stays, and neither is a
    t.me/telegram.me link to this group's own username, a
    message in this group, @themiopoint, or a message
    there. Admins/owner
    exempt; bot commands (no
    links) never match."""
    msg = update.message
    if msg is None or not msg.text or msg.from_user is None \
            or msg.from_user.is_bot:
        return False
    chat = update.effective_chat
    if chat is None or getattr(chat, "type", None) == "private":
        return False
    if not _chat_is_allowed(chat.id):
        return False
    if not _has_disallowed_link(msg.text,
                                getattr(chat, "username", None)):
        return False
    if await _is_admin(int(msg.from_user.id)):
        return False
    try:
        await msg.delete()
    except Exception:
        return False
    name = msg.from_user.first_name or "کاربر"
    warn = f"🚫 {name}، ارسال لینک تو گروه ممنوعه و پیامت حذف شد."
    try:
        await context.bot.send_message(
            chat_id=chat.id, text=warn,
            entities=_ents(warn, mentions=[(name, msg.from_user.id)]))
    except Exception:
        pass
    return True


# --- generic text router -------------------------------------------------------

async def _forwarded_panel_claim(update: Update,
                                 context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Forwarded «تراکنش‌های اخیر» panel = automatic deposit.

    Meowie edits its panel in place and Telegram hands this bot the
    pre-edit text on replies, so reply-claims cannot read the real
    transfer (Saeed, 2026-12-15). A FORWARDED panel carries the
    full current text. The forwarder is credited when the panel's
    source account matches their registered bank account; the
    tx_key guard stops the same transfer crediting twice.
    """
    msg = update.effective_message
    if msg is None or not msg.text or msg.from_user is None \
            or msg.from_user.is_bot:
        return False
    origin = getattr(msg, "forward_origin", None)
    sender = getattr(origin, "sender_user", None) if origin else None
    if sender is None:
        sender = getattr(msg, "forward_from", None)
    # Only a panel forwarded FROM a bot counts — a hand-typed or
    # copied panel has no bot origin. When BANK_BOT_USERNAME is set,
    # it must be exactly the Meowie bank bot (Saeed, 2026-12-15:
    # «اگه پیام فوروارد شده رو کسی ادیت بزنه چی؟» — edited forwards
    # never reach on_text at all, filters.TEXT excludes them).
    if sender is None or not getattr(sender, "is_bot", False) \
            or _from_own_bot(context, sender):
        return False
    if not _is_bank_bot(sender):
        return False
    entries = (rules.deposit_transactions_entries(
                   msg.text, settings.bank_account_number)
               or rules.deposit_transactions_entries(
                   msg.text, "445566778899"))
    if not entries:
        # Other-destination panel: silent stop, no error/guide.
        return _other_destination_panel(msg.text)
    entry = entries[0]
    amount = entry["amount"]
    if amount < settings.min_entry or not entry["occurred_at"]:
        return False
    user = await _ensure_user(update)
    if user is None or await db.is_banned(int(user["telegram_id"])):
        return False
    source = entry.get("source_account")
    if not source:
        # No identifiable source account = cannot prove it is the
        # forwarder's own deposit; forwarding someone else's panel
        # must not credit (audit 2026-12-18, second pass).
        err = ("❌ شماره حساب مبدا تو این پنل مشخص نیست؛ "
               "پنل کامل «تراکنش های اخیر» خودت رو فوروارد کن.")
        await msg.reply_text(err, entities=_ents(err))
        return True
    if source and user.get("bank_account") and \
            str(user["bank_account"]) != source:
        err = "❌ این پنل مال حساب ثبت‌شده تو نیست."
        await msg.reply_text(err, entities=_ents(err))
        return True
    if source and not user.get("bank_account"):
        err = ("❌ اول حسابت رو ثبت کن: روی پنل «بانک میویی» ریپلای "
               "بزن و بنویس: ثبت حساب — بعد پنل تراکنش‌ها رو فوروارد کن.")
        await msg.reply_text(err, entities=_ents(err))
        return True
    key, limit = _deposit_tx_identity(msg.text, amount,
                                      int(user["telegram_id"]))
    new_balance = await db.claim_deposit(
        int(user["telegram_id"]), msg.chat_id, msg.message_id, amount,
        tx_key=key, tx_limit=limit)
    if new_balance is None:
        err = "⚠️ این تراکنش قبلاً ثبت و شارژ شده."
        await msg.reply_text(err, entities=_ents(err))
        return True
    ok = ("✅ واریزت خودکار ثبت و شارژ شد 🪙\n"
          f"💰 مبلغ واریز: {fmt(amount)} میو پوینت\n"
          f"🪙 موجودی جدیدت: {fmt(new_balance)} میو پوینت")
    await msg.reply_text(ok, entities=_ents(ok))
    return True


async def _adjust_balance_cmd(update: Update,
                              context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Owner-only «اصلاح موجودی -6m» / «اصلاح موجودی +5m».

    Reply to the target player's message, or no reply to adjust
    Saeed's own balance (undoing the fake 6,000,000 test credit,
    2026-12-15). Nobody else can use it.
    """
    msg = update.effective_message
    if msg is None or not msg.text:
        return False
    text = msg.text.strip()
    if not text.startswith("اصلاح موجودی"):
        return False
    if not _is_owner(update.effective_user.id
                     if update.effective_user else None):
        return True  # silently ignore non-owner attempts
    arg = text[len("اصلاح موجودی"):].strip()
    sign = -1 if arg.startswith("-") else 1
    amount = _parse_coin_amount(arg.lstrip("+-").strip())
    if amount is None:
        err = "❌ برای مثال: \u200fاصلاح موجودی -6m، \u200fاصلاح موجودی +10م، \u200fاصلاح موجودی +10m، \u200fاصلاح موجودی +10b"
        await msg.reply_text(err, entities=_ents(err))
        return True
    target = update.effective_user
    if (msg.reply_to_message is not None
            and msg.reply_to_message.from_user is not None
            and not msg.reply_to_message.from_user.is_bot):
        target = msg.reply_to_message.from_user
    await db.ensure_user(target.id, target.username, target.first_name)
    new_balance = await db.adjust_balance(int(target.id), sign * amount)
    if new_balance is None:
        err = "❌ موجودی بازیکن برای این کسر کافی نیست."
        await msg.reply_text(err, entities=_ents(err))
        return True
    ok = (f"✅ موجودی اصلاح شد: {'−' if sign < 0 else '+'}{fmt(amount)} "
          f"میو پوینت\n🪙 موجودی جدید: {fmt(new_balance)} میو پوینت")
    await msg.reply_text(ok, entities=_ents(ok))
    return True


async def _owner_custom_emoji_reply(update: Update) -> bool:
    """Owner-only premium-emoji id echo (Saeed 2026-12-22: he cannot
    send a premium sticker in the main chat to change the 🏦 bank
    emoji, so he sends it here instead). In a PRIVATE chat with the
    bot, a message from the owner that is just premium emoji (no
    command words, not a reply to a panel) gets a reply listing each
    custom_emoji_id with its fallback emoji, tap-to-copy. Group
    messages, other users, edited messages and ordinary owner
    messages without premium emoji are untouched."""
    msg = update.effective_message
    chat = update.effective_chat
    user = update.effective_user
    if (msg is None or not msg.text or update.edited_message is not None
            or chat is None or getattr(chat, "type", None) != "private"
            or user is None or not _is_owner(int(user.id))
            or msg.reply_to_message is not None):
        return False
    ents = [e for e in (msg.entities or [])
            if str(getattr(e, "type", "")) == "custom_emoji"
            and getattr(e, "custom_emoji_id", None)]
    if not ents:
        return False
    raw = msg.text.encode("utf-16-le")
    spans = []
    lines = []
    for e in sorted(ents, key=lambda x: x.offset):
        start, end = e.offset * 2, (e.offset + e.length) * 2
        if start < 0 or end > len(raw) or start >= end:
            continue
        fallback = raw[start:end].decode("utf-16-le", "replace")
        spans.append((start, end))
        lines.append((fallback, str(e.custom_emoji_id)))
    if not lines:
        return False
    # Only an emoji-only message is an id request; a command that
    # merely contains a premium emoji keeps its normal routing.
    rest = raw
    for start, end in sorted(spans, reverse=True):
        rest = rest[:start] + rest[end:]
    if any(ch.isalnum() for ch in rest.decode("utf-16-le", "replace")):
        return False
    text = "آیدی ایموجی پریمیوم:\n" + "\n".join(
        f"{fallback} {cid}" for fallback, cid in lines)
    await msg.reply_text(
        text, entities=_ents(text, code=tuple(cid for _f, cid in lines)))
    return True


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Route plain group text. Reply-to-panel amounts are checked first."""
    msg = update.effective_message
    if msg is None or not msg.text:
        return
    # Record Meowie panel ownership while its reply chain is still
    # visible (top-level message); later «ثبت حساب» replies arrive
    # without the nested chain. No-op for non-bank-bot messages.
    await _observe_bank_panel(update, context)
    if await _owner_custom_emoji_reply(update):
        return
    if _is_deposit_guide_reply(msg):
        return  # reply to the deposit guide: total silence (above)
    text = msg.text.strip()
    if _is_register_account_command(text):
        await register_account_cmd(update, context)
        return
    if await _forwarded_panel_claim(update, context):
        return
    if await _adjust_balance_cmd(update, context):
        return
    if await _auto_charge_receipt(update, context):
        return
    if await _claim_receipt_reply(update, context):
        return
    if update.edited_message is not None:
        return  # edits only matter for Meowie receipts, above
    # Admin panel trigger + add-admin reply run BEFORE the
    # player gate: a non-owner admin must be able
    # to open the panel in a private chat too.
    if text == "پنل مدیریت":
        await admin_cmd(update, context)
        return
    # Leaderboard trigger («لیدربرد», Saeed 2026-12-11 ~23:47) also
    # runs before the owner-only gate: group members open it in
    # the group and non-owner admins in a private chat.
    if text == "لیدربرد":
        await leaderboard_cmd(update, context)
        return
    # Deposit intent (Saeed, 2026-12-15): player types
    # «8m 445566778899» to Meowie; Meowie edits its guide panel
    # into the receipt, so a later «ثبت تراکنش» reply reaches this
    # bot with the GUIDE text, not the receipt. Remember the
    # amount so ثبت تراکنش can use it (owner-approved).
    _parts = text.split()
    if len(_parts) == 2 and _norm_digits(_parts[1]) in (
            settings.bank_account_number, "445566778899"):
        _amt = _parse_coin_amount(_parts[0])
        if _amt and update.effective_user is not None:
            await rds.get_redis().set(
                f"dep_intent:{msg.chat_id}:{update.effective_user.id}",
                str(_amt), ex=3600)
    if await _anti_spam(update, context):
        return
    if await _private_setup_reply(update, context):
        return
    if await _private_password_reply(update, context):
        return
    if await _admin_add_reply(update, context):
        return
    if await _admin_lookup_reply(update, context):
        return
    if await _admin_bcast_reply(update, context):
        return
    if await _admin_ban_reply(update, context):
        return
    if await _admin_fee_reply(update, context):
        return
    if await _admin_welcome_reply(update, context):
        return
    if await _admin_ticket_reply(update, context):
        return
    if not await _player_allowed(update):
        return
    # A game emoji sent as TEXT (premium/custom emoji from a pack,
    # or plain emoji typed with other text) is NOT a Telegram dice
    # roll — no dice.value exists, so it can never count. Saeed
    # 2026-12-18 «بازم اسلات روش ریپ میزنی نمیخونه»: instead of
    # silence, tell the player on the table panel exactly how.
    if text.strip() in services.GAME_EMOJI.values() \
            and msg.reply_to_message is not None \
            and msg.reply_to_message.from_user is not None \
            and msg.reply_to_message.from_user.is_bot:
        text_out = ("⚠️ این ایموجی متنی/پریمیومه، پرتاب واقعی نیست "
                    "و حساب نشد. دکمه «کپی ایموجی» زیر میز رو بزن، "
                    "بعد روی همین پنل ریپلای کن و ایموجی ساده رو "
                    "تنها بفرست تا اسلات واقعی بچرخه.")
        await msg.reply_text(text_out, entities=_ents(text_out))
        return
    # Maintenance/ban notices only for actual bot commands or replies
    # to a bot panel — never for ordinary group chatter, otherwise
    # the bot would spam the group on every message.
    _first = text.split()[0] if text.split() else ""
    _command_like = (
        _first in ("قمار", "کازینو", "موجودی", "بانک", "پروفایل", "پروف",
                   "تاریخچه", "تیکت", "تاس", "بولینگ", "بسکتبال", "دارت",
                   "پنالتی", "فوتبال",
                   "شیر", "ثبت", "انتقال", "میو", "میز")
        or (msg.reply_to_message is not None
            and msg.reply_to_message.from_user is not None
            and msg.reply_to_message.from_user.is_bot))
    # Maintenance mode: game/bank commands stop for everyone but
    # admins (admin commands above already passed through).
    if _command_like and await _maintenance_blocked(update):
        await msg.reply_text(MAINTENANCE_TEXT, entities=_ents(MAINTENANCE_TEXT))
        return
    # Banned users cannot play, join or use the bank at all. (Admin
    # panel flows above already returned, so a banned admin can
    # still work in the panel.)
    user = update.effective_user
    if _command_like and user is not None and await db.is_banned(int(user.id)):
        await msg.reply_text(BANNED_TEXT, entities=_ents(BANNED_TEXT))
        return
    if not _command_like:
        # Still allow reply-to-panel flows below (amounts etc. are
        # replies to bot messages, already command-like); plain
        # chatter needs no further routing.
        if msg.reply_to_message is None:
            return
    if await _bank_change_account_reply(update, context):
        return
    if await _bank_withdraw_reply(update, context):
        return
    if await panel_reply(update, context):
        return
    if await _mini_amount_reply(update, context):
        return
    if await _ticket_reply(update, context):
        return
    # Saeed 2026-12-11 ~18:37 Tehran: a table is started ONLY by
    # typing «قمار» — «میو کازینو» is only the bot's name, never a
    # command. Typing it must NOT open a table; correct the member
    # instead. («کازینو» alone still works as the old alias, below.)
    _wrong = re.sub(
        r"[^\w\s]", "",
        " ".join(text.split()).lower().replace("ي", "ی").replace("ك", "ک"),
    ).strip()
    if _wrong in {"میو کازینو", "کازینو میویی", "کازینو میو",
                  "meowie casino", "meowie"}:
        await msg.reply_text(
            "برای شروع میز قمار بنویس: قمار یا کازینو\n"
            "«میو کازینو» فقط اسم باته، دستور نیست."
        , entities=_ents("برای شروع میز قمار بنویس: قمار یا کازینو\n"
            "«میو کازینو» فقط اسم باته، دستور نیست."))
        return
    if await _private_typed_cmd(update, context, text):
        return
    if text.startswith("میز خصوصی"):
        await _private_table_cmd(update, context, text)
    elif text in ("پروفایل", "پروف"):
        await profile_cmd(update, context)
    elif text in ("تاریخچه بانک", "تاریخچه واریز و برداشت", "تاریخچه واریز برداشت"):
        await history_cmd(update, context, bank_only=True)
    elif text == "تاریخچه":
        await history_cmd(update, context)
    elif text == "تیکت پشتیبانی" or text == "تیکت":
        await ticket_cmd(update, context)
    elif text.startswith("تیکت پشتیبانی "):
        await ticket_cmd(update, context, text[len("تیکت پشتیبانی "):])
    elif text == "تاس" or text.startswith("تاس "):
        await mini_game_cmd(update, context, "dice", text[3:].strip())
    elif text == "بولینگ" or text.startswith("بولینگ "):
        await mini_game_cmd(update, context, "bowling", text[6:].strip())
    elif text == "بسکتبال" or text.startswith("بسکتبال "):
        await mini_game_cmd(update, context, "basketball", text[8:].strip())
    elif text == "دارت" or text.startswith("دارت "):
        await mini_game_cmd(update, context, "dart", text[4:].strip())
    elif text == "پنالتی" or text.startswith("پنالتی "):
        await mini_game_cmd(update, context, "penalty", text[6:].strip())
    elif text == "فوتبال" or text.startswith("فوتبال "):
        await mini_game_cmd(update, context, "penalty", text[6:].strip())
    elif text in ("شیر یا خط", "شیر و خط") or text.startswith("شیر یا خط ") \
            or text.startswith("شیر و خط "):
        rest = text.split("خط", 1)[1].strip()
        await mini_game_cmd(update, context, "coin", rest)
    elif text == "موجودی":
        await balance_cmd(update, context)
    elif _wrong in ("بانک", "بانک میویی"):
        # Saeed 2026-12-12: «بانک میویی» is an alias for «بانک» —
        # both bring up the same bank panel.
        await bank_cmd(update, context)
    elif text == "ثبت تراکنش" or text.startswith("ثبت تراکنش "):
        # «ثبت تراکنش 8m» manual claim (Saeed screenshot 2026-12-15
        # 00:24 «باز گاف دادی»): the error text itself tells players
        # to add the amount, so the router must accept it — exact
        # match only meant that command was silently ignored.
        await register_tx_cmd(update, context)
    elif _is_register_account_command(text):
        # «ثبت حساب»/«ثبت حساب میویی»/«ثبت کارت میویی» replied to the
        # «بانک میویی» panel — number read off the panel (2026-12-12).
        await register_account_cmd(update, context)
    elif (transfer_match := _TRANSFER_RE.match(text)) is not None:
        # «انتقال میو پوینت 10م» replied to the recipient (Saeed,
        # 2026-12-12) — min 1 coin, 10% fee on top to sender.
        await transfer_cmd(update, context, transfer_match.group(1))
    elif rules.is_table_command(text):
        # Saeed, 2026-12-11 ~23:48 Tehran: BOTH «قمار» and
        # «کازینو» open a table, exactly alike — menu, amount
        # shortcut and «همه». This settles the old open question
        # about removing the «کازینو» alias: NO, keep it. The
        # «میو کازینو» / «کازینو میویی» redirect above still
        # catches the bot's NAME first, so only bare «کازینو»
        # (and its amount variants) reach here.
        await qamar_cmd(update, context)
    # Anything else: ignore (group chat noise).
