"""Telegram handlers — game flow (restyled 2026-12-11, see services.py).

Message flow (group):
  موجودی            -> «💰 حسابت:» + 💎 <balance> button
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
  [both set]        -> table is created automatically; also `کازینو`
                       creates it if a complete draft exists
  قمار 5000000 / قمار همه -> shortcut: 2-player table, no setup panel
                       (entry must be >= MIN_ENTRY = 5,000,000)
  [tap بشین سر میز]  -> join (entry deducted atomically)
  [table full]      -> each player REPLYs to the table message with
                       the Telegram 🎰 slot-machine emoji, exactly ONCE.
                       Telegram rolls it (dice value 1-64); that value
                       IS the score, symbols are decoded from it.
  [all spins done]  -> winner announced, 90% of pot paid, 10% commission;
                       tie -> entry refunded to all players
  بانک                 -> deposit guide («💎 شارژ میو پوینت») with
                       the intermediary account (445566778899, not the
                       reference bot's 864932348810) + 💰 شارژ حساب /
                       💸 برداشت / 🏦 حساب من / copy / back buttons.
                       شارژ shows the deposit steps; برداشت asks for an
                       amount (min 5,000,000) and DEDUCTS it from the
                       player's balance atomically, then registers the
                       request for admin review. شماره حساب من asks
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
transfer, daily bonus, tickets, leaderboard — in Saeed's group,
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
import re
import secrets
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from . import db, logguard, redis_client as rds, services
from .config import fmt, premium_emoji_id, settings
from .premium import premium_entities
from .wheel import ROUNDS_PER_PLAYER, spin_result

FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _norm_digits(s: str) -> str:
    return s.translate(FA_DIGITS).replace(",", "").replace("٬", "").strip()


def _parse_amount(text: str) -> int | None:
    """Plain integer only — for IDs (user/ticket/tx), never money."""
    t = _norm_digits(text)
    if not re.fullmatch(r"\d+", t):
        return None
    try:
        return int(t)
    except ValueError:
        return None


def _parse_coin_amount(raw: str) -> int | None:
    """Money amount with optional shorthand (Saeed, 2026-12-12):
    «10m»/«10م» -> 10,000,000; «1.5م» -> 1,500,000;
    «5000k»/«5000هزار» -> 5,000,000; «10000000» -> itself.
    Persian/Arabic digits and thousands separators are normalised
    first; «۱۰م» works too. Returns None when the text is not a
    whole positive amount (e.g. «1.2345k» = 1,234.5). Used for
    every player-typed amount: قمار entry, setup-panel reply,
    mini-games, transfer and withdrawal."""
    t = _norm_digits(raw).replace(" ", "").lower()
    mult = 1
    if t.endswith(("میلیون", "م", "m")):
        mult = 1_000_000
        t = t[: -len("میلیون")] if t.endswith("میلیون") else t[:-1]
    elif t.endswith(("هزار", "k")):
        mult = 1_000
        t = t[: -len("هزار")] if t.endswith("هزار") else t[:-1]
    if not re.fullmatch(r"\d+(?:\.\d+)?", t):
        return None
    try:
        value = Decimal(t) * mult
    except InvalidOperation:
        return None
    if value != value.to_integral_value() or value <= 0:
        return None
    return int(value)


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
    if _is_owner(int(user.id)):
        return True
    chat = update.effective_chat
    if chat is None:
        return False
    if getattr(chat, "type", None) == "private":
        return False  # owner already returned True above
    if settings.allowed_chat_id and int(chat.id) != settings.allowed_chat_id:
        return False
    return await db.is_admin_in_db(int(user.id))


MAINTENANCE_TEXT = "🔧 بات در حال تعمیر است، لطفاً چند دقیقه دیگه برگرد."
BANNED_TEXT = "⛔ شما توسط ادمین مسدود شده‌اید."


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
    ALLOWED_CHAT_ID is still 0 (Saeed has not given the group id
    yet), group chats are not blocked — only private chats are
    owner-only already.
    """
    chat = update.effective_chat
    if chat is None:
        return False
    user = update.effective_user
    user_id = int(user.id) if user is not None else None
    if getattr(chat, "type", None) == "private":
        return _is_owner(user_id)
    if settings.allowed_chat_id:
        return int(chat.id) == settings.allowed_chat_id
    return True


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


async def _rate_limited(user_id: int, action: str, seconds: int = 2) -> bool:
    """True if the user already did this action within `seconds`."""
    client = rds.get_redis()
    key = f"rate:{user_id}:{action}"
    return await client.set(key, "1", nx=True, ex=seconds) is None


def _btn(text: str, callback_data: str, style: str | None = None,
         emoji: str | None = None) -> InlineKeyboardButton:
    """One inline button, with Bot API 9.4 colour + premium icon.

    ``style`` is one of 'primary' (blue), 'success' (green),
    'danger' (red) — the ONLY colours Telegram allows, no hex.
    At most one 'primary' per screen, 'danger' only for a real
    destructive action (closing a table). Old Telegram clients
    (before 2026-02-09) ignore style and show the default button —
    it still works.
    ``emoji`` is a concept name from config.premium_emoji_id
    ('wheel', 'diamond', 'fire', 'crown', 'money', 'swords', 'coin'). When
    its custom_emoji_id is configured, Telegram shows that premium
    emoji BEFORE the label; when it is empty (not configured yet),
    the button is sent without an icon and the unicode emoji in
    the label stays as the fallback. Needs PTB >= 22.7 (see
    requirements.txt) and a Premium bot owner (Saeed, 2026-12-11).
    """
    kwargs: dict = {}
    if style is not None:
        kwargs["style"] = style
    icon = premium_emoji_id(emoji) if emoji else None
    if icon is not None:
        kwargs["icon_custom_emoji_id"] = icon
    return InlineKeyboardButton(text, callback_data=callback_data, **kwargs)


def _ents(text: str) -> list:
    """Premium-emoji entities for a message text (``[]`` when none
    apply — see app/premium.py). Passed to every reply/send/edit of
    a main screen so its 🎰/🔥/👑/💰/⚔️ show as the premium emoji
    Saeed picked, with the unicode emoji as the fallback."""
    return premium_entities(text)


# --- /start, /help -----------------------------------------------------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _player_allowed(update):
        return
    await _ensure_user(update)
    text = (
        "💎 سلام! من بات Meowie bot casino هستم.\n\n"
        "برای شروع میز قمار بنویس: قمار یا کازینو\n"
        "«میو کازینو» فقط اسم باته، دستور نیست.\n\n"
        "تو گروه بنویس:\n"
        "• `قمار` یا `کازینو` — ساخت میز چرخ شانس\n"
        "• `قمار 5000000` یا `قمار 10م` یا `قمار 10m` — میز دوئل با مبلغ شرط\n"
        "• `قمار همه` — میز دوئل با کل حسابت\n"
        "• حداقل مبلغ شرط: ۵٬۰۰۰٬۰۰۰ میوپوینت\n"
        "• `موجودی` — دیدن میو پوینت‌هات\n"
        "• `انتقال میو پوینت 10م` — انتقال به یه بازیکن دیگه "
        "(روی پیامش ریپلای بزن؛ حداقل ۱٬۰۰۰٬۰۰۰، کارمزد ۱۰٪ از فرستنده)\n"
        "• `لیدربرد` — لیدربرد کازینو\n"
        "• `پروفایل` — آمار شخصی‌ت\n"
        "• `تاریخچه` / `تاریخچه بانک` — تراکنش‌ها و واریز/برداشت\n"
        "• `تیکت پشتیبانی` — مشکلت رو بفرست، ادمین جواب می‌ده\n"
        "• `تاس 5000000` — دوئل تاس 🎲\n"
        "• `بولینگ 5000000` — دوئل بولینگ 🎳\n"
        "• `بسکتبال 5000000` — دوئل بسکتبال 🏀\n"
        "• `دارت 5000000` — دوئل دارت 🎯\n"
        "• `بانک` / `بانک میویی` — شارژ میو پوینت و شماره حساب واسطه\n"
        "• `ثبت تراکنش` — ثبت درخواست بررسی تراکنش\n"
        "• `جایزه روزانه` — گرفتن جایزه روزانه\n\n"
        "سکه‌ها مجازی هستن (میو پوینت)، پول واقعی نیست. 💎"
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
    toggle = "🟢 روشن کردن بات" if maintenance else "🔧 خاموش کردن بات (تعمیر)"
    return InlineKeyboardMarkup([
        [_btn("🔄 بروزرسانی وضعیت", "admin:refresh")],
        [_btn("👑 ادمین‌ها", "admin:list"),
         _btn("💸 برداشت‌های اخیر", "admin:withdrawals")],
        [_btn("🏆 برترین‌ها", "admin:top"),
         _btn("🎲 بازی‌های اخیر", "admin:games")],
        [_btn("🔍 جستجوی کاربر", "admin:lookup"),
         _btn("📣 پیام همگانی", "admin:bcast")],
        [_btn("🚫 مسدودها", "admin:bans"),
         _btn("⚙️ کارمزد برداشت", "admin:fees")],
        [_btn("🎫 تیکت‌های پشتیبانی", "admin:tickets")],
        [_btn(toggle, "admin:maint",
              style="success" if maintenance else "danger")],
        [_btn("🧹 پاک‌کردن لاگ‌ها", "admin:cleanlogs")],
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
            await update.message.reply_text("⛔ این پنل فقط برای ادمین‌های باته.")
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
    if not await _admin_allowed(update):
        return False
    target = _parse_amount(msg.text.strip())
    if target is None:
        await msg.reply_text("❌ آیدی تلگرام باید فقط عدد باشه، مثلاً 123456789")
        return True
    if target == settings.owner_id:
        await msg.reply_text("👑 این آیدی خود مالکه، همیشه ادمینه و نیازی به اضافه کردن نیست.")
        return True
    added = await db.add_admin(target, user_id)
    await rds.get_redis().delete(f"admin_add:{chat_id}:{user_id}")
    if added:
        await msg.reply_text(f"✅ ادمین اضافه شد: {target}")
    else:
        await msg.reply_text(f"ℹ️ کاربر {target} قبلاً ادمین بود.")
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
        await msg.reply_text("❌ آیدی تلگرام باید فقط عدد باشه، مثلاً 123456789")
        return True
    stats = await db.user_stats(target)
    chat_id = update.effective_chat.id
    user_id = int(update.effective_user.id)
    await rds.get_redis().delete(f"admin_lookup:{chat_id}:{user_id}")
    if stats is None:
        await msg.reply_text(f"❌ کاربر {target} پیدا نشد — هنوز بات رو استفاده نکرده.")
        return True
    await msg.reply_text(services.admin_user_text(stats))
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
        [_btn("✅ ارسال به همه", "admin:bcast:send", style="primary")],
        [_btn("❌ لغو", "admin:bcast:cancel")],
    ])
    await msg.reply_text(
        "📣 پیش‌نمایش پیام همگانی\n"
        "━━━━━━━━━━━━━━\n"
        f"{text}\n"
        "━━━━━━━━━━━━━━\n"
        "مطمئنی؟ بعد از ارسال دیگه نمی‌شه پسش گرفت.",
        reply_markup=keyboard,
    )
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
        await msg.reply_text("❌ آیدی تلگرام باید فقط عدد باشه، مثلاً 123456789")
        return True
    reason = parts[1].strip() if len(parts) > 1 else None
    chat_id = update.effective_chat.id
    user_id = int(update.effective_user.id)
    if target == settings.owner_id:
        await msg.reply_text("👑 مالک رو نمی‌شه مسدود کرد.")
        return True
    banned = await db.ban_user(target, user_id, reason)
    await rds.get_redis().delete(f"admin_ban:{chat_id}:{user_id}")
    if banned:
        await msg.reply_text(
            f"🚫 کاربر {target} مسدود شد."
            + (f"\nدلیل: {reason}" if reason else ""))
    else:
        await msg.reply_text(f"ℹ️ کاربر {target} قبلاً مسدود بود.")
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
        await msg.reply_text("ℹ️ این تیکت قبلاً جواب داده یا بسته شده.")
        return True
    try:
        await context.bot.send_message(
            chat_id=int(ticket["user_id"]),
            text=f"🎫 جواب تیکت پشتیبانی #{ticket['id']} 💎\n"
                 "━━━━━━━━━━━━━━\n" + msg.text.strip())
    except Exception:
        pass
    await msg.reply_text(f"✅ جواب تیکت #{ticket['id']} برای کاربر فرستاده شد.")
    return True


async def _admin_list_keyboard(admins: list[dict]) -> InlineKeyboardMarkup:
    rows = [[_btn("➕ اضافه کردن ادمین", "admin:add", style="primary")]]
    for a in admins:
        rows.append([_btn(f"🗑️ حذف {a['telegram_id']}",
                          f"admin:rm:{a['telegram_id']}", style="danger")])
    rows.append([_btn("⬅️ برگرد", "admin:back")])
    return InlineKeyboardMarkup(rows)


def _withdrawals_keyboard(rows: list[dict]) -> InlineKeyboardMarkup:
    """One ✅ / ❌ pair per PENDING withdrawal (reviewed ones get no
    buttons — their state is already final). Buttons carry the
    sequential withdrawal number (#N from withdraw_no_seq) so an
    admin can tell two same-amount requests apart."""
    keyboard_rows = []
    for r in rows:
        if not r.get("review_status"):
            amount = fmt(-int(r["amount"]))
            no = r.get("withdraw_no")
            label = f"#{no} · {amount}" if no is not None else amount
            keyboard_rows.append([
                _btn(f"✅ تایید {label}", f"admin:wd:ok:{r['id']}", style="success"),
                _btn(f"❌ رد {label}", f"admin:wd:no:{r['id']}", style="danger"),
            ])
    keyboard_rows.append([_btn("⬅️ برگرد", "admin:back")])
    return InlineKeyboardMarkup(keyboard_rows)


async def _show_withdrawals(query) -> None:
    rows = await db.recent_withdrawals()
    fee = await db.get_withdraw_fee()
    text = services.admin_withdrawals_text(rows, fee)
    await query.edit_message_text(
        text, reply_markup=_withdrawals_keyboard(rows), entities=_ents(text))


async def _show_fee_settings(query) -> None:
    """«⚙️ کارمزد برداشت» screen — current fee and the button to
    set it (reply-to-prompt, same pattern as add-admin / ban)."""
    fee = await db.get_withdraw_fee()
    text = services.admin_fee_text(fee)
    keyboard = InlineKeyboardMarkup([
        [_btn("✏️ تنظیم کارمزد برداشت", "admin:fee:set", style="primary")],
        [_btn("⬅️ برگرد", "admin:back")],
    ])
    await query.edit_message_text(
        text, reply_markup=keyboard, entities=_ents(text))


async def _admin_fee_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Reply to the withdrawal-fee prompt with the value.

    Accepted: a fixed amount in میو پوینت (e.g. "50000") or a
    percent (e.g. "1%") — stored as the raw string, nothing is
    computed from it until Saeed confirms the real values from
    member screenshots. Replying «حذف» clears the value back to
    «تعیین نشده». Returns True if handled."""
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
        await msg.reply_text("🗑️ کارمزد برداشت پاک شد — الان «تعیین نشده» است.")
        return True
    if not re.fullmatch(r"\d+%?", text):
        await msg.reply_text(
            "❌ مقدار باید مبلغ ثابت باشه (مثلاً 50000) یا درصد (مثلاً 1%).\n"
            "برای پاک کردن، «حذف» بفرست.")
        return True
    await db.set_withdraw_fee(text)
    await msg.reply_text(f"✅ کارمزد برداشت تنظیم شد: {text}")
    return True


async def _show_bans(query) -> None:
    rows = await db.list_banned()
    text = services.admin_bans_text(rows)
    keyboard_rows = [[_btn("➕ مسدود کردن", "admin:ban", style="primary")]]
    for r in rows:
        keyboard_rows.append([_btn(f"✅ رفع مسدودیت {r['telegram_id']}",
                                   f"admin:unban:{r['telegram_id']}")])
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

    if data in ("admin:refresh", "admin:back"):
        await query.answer()
        await _show_panel()
        return

    if data == "admin:list":
        admins = await db.list_admins()
        text = services.admin_list_text(admins, settings.owner_id)
        await query.edit_message_text(
            text, reply_markup=await _admin_list_keyboard(admins),
            entities=_ents(text))
        await query.answer()
        return

    if data == "admin:add":
        await query.answer()
        msg = await context.bot.send_message(
            chat_id=chat_id,
            text="👑 اضافه کردن ادمین\n\n"
                 "آیدی عددی تلگرام ادمین جدید رو در جواب همین پیام بفرست.\n"
                 "مثلاً 123456789",
        )
        await rds.get_redis().set(
            f"admin_add:{chat_id}:{user_id}",
            json.dumps({"panel_message_id": msg.message_id}),
            ex=settings.table_ttl_seconds,
        )
        return

    if data == "admin:withdrawals":
        await _show_withdrawals(query)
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
        msg = await context.bot.send_message(
            chat_id=chat_id,
            text="💸 تنظیم کارمزد برداشت\n\n"
                 "مقدار رو در جواب همین پیام بفرست — مبلغ ثابت\n"
                 "(مثلاً 50000) یا درصد (مثلاً 1%).\n"
                 "برای پاک کردن، «حذف» بفرست.",
        )
        await rds.get_redis().set(
            f"admin_set_fee:{chat_id}:{user_id}",
            json.dumps({"panel_message_id": msg.message_id}),
            ex=settings.table_ttl_seconds,
        )
        return

    if data.startswith("admin:wd:"):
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
        await _show_withdrawals(query)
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
        msg = await context.bot.send_message(
            chat_id=chat_id,
            text="🔍 جستجوی کاربر\n\n"
                 "آیدی عددی تلگرام کاربر رو در جواب همین پیام بفرست.\n"
                 "مثلاً 123456789",
        )
        await rds.get_redis().set(
            f"admin_lookup:{chat_id}:{user_id}",
            json.dumps({"panel_message_id": msg.message_id}),
            ex=settings.table_ttl_seconds,
        )
        return

    if data == "admin:bcast":
        await query.answer()
        msg = await context.bot.send_message(
            chat_id=chat_id,
            text="📣 پیام همگانی\n\n"
                 "متن پیام رو در جواب همین پیام بفرست.\n"
                 "قبل از ارسال، پیش‌نمایش رو با دکمه تایید نشونت می‌دم.",
        )
        await rds.get_redis().set(
            f"admin_bcast:{chat_id}:{user_id}",
            json.dumps({"panel_message_id": msg.message_id}),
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
                await context.bot.send_message(chat_id=uid, text=text)
                sent += 1
            except Exception:
                failed += 1
            if (i + 1) % 20 == 0:
                await asyncio.sleep(0.1)
        report = (
            "📣 پیام همگانی ارسال شد\n"
            "━━━━━━━━━━━━━━\n"
            f"✅ رسیده: {sent}\n"
            f"❌ نرسیده: {failed}\n"
            f"🚫 مسدود (رد شد): {skipped}"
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
        msg = await context.bot.send_message(
            chat_id=chat_id,
            text="🚫 مسدود کردن کاربر\n\n"
                 "آیدی عددی تلگرام کاربر رو در جواب همین پیام بفرست.\n"
                 "می‌تونی دلیل رو هم بعدش بنویسی، مثلاً:\n"
                 "123456789 تقلب",
        )
        await rds.get_redis().set(
            f"admin_ban:{chat_id}:{user_id}",
            json.dumps({"panel_message_id": msg.message_id}),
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
        kb = [[_btn(f"💬 جواب #{r['id']}", f"admin:ticket:answer:{r['id']}"),
               _btn(f"🚫 بستن #{r['id']}", f"admin:ticket:close:{r['id']}",
                    style="danger")] for r in rows]
        kb.append([_btn("⬅️ برگرد", "admin:back")])
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb),
                                      entities=_ents(text))
        await query.answer()
        return

    if data.startswith("admin:ticket:answer:"):
        ticket_id = _parse_amount(data.split(":")[-1])
        await query.answer()
        msg = await context.bot.send_message(
            chat_id=chat_id,
            text=f"🎫 جواب تیکت #{ticket_id}\n\nجوابت رو در جواب همین پیام بفرست؛"
                 " مستقیم برای کاربر ارسال می‌شه.")
        await rds.get_redis().set(
            f"admin_ticket:{chat_id}:{user_id}",
            json.dumps({"panel_message_id": msg.message_id, "ticket_id": ticket_id}),
            ex=settings.table_ttl_seconds)
        return

    if data.startswith("admin:ticket:close:"):
        ticket_id = _parse_amount(data.split(":")[-1])
        ticket = await db.close_ticket(ticket_id, user_id) if ticket_id else None
        await query.answer("🚫 تیکت بسته شد." if ticket else "ℹ️ این تیکت قبلاً بسته شده.")
        if ticket:
            try:
                await context.bot.send_message(
                    chat_id=int(ticket["user_id"]),
                    text=f"🎫 تیکت پشتیبانی #{ticket['id']} بسته شد.")
            except Exception:
                pass
        rows = await db.open_tickets()
        text = services.tickets_text(rows)
        kb = [[_btn(f"💬 جواب #{r['id']}", f"admin:ticket:answer:{r['id']}"),
               _btn(f"🚫 بستن #{r['id']}", f"admin:ticket:close:{r['id']}",
                    style="danger")] for r in rows]
        kb.append([_btn("⬅️ برگرد", "admin:back")])
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb),
                                      entities=_ents(text))
        return

    if data == "admin:maint":
        current = await db.maintenance_on()
        await db.set_maintenance(not current)
        await query.answer(
            "🔧 بات خاموش شد (حالت تعمیر)" if not current else "🟢 بات روشن شد")
        await _show_panel()
        return

    if data == "admin:cleanlogs":
        report = logguard.cleanup_logs(
            settings.log_dir, settings.log_retention_days, settings.log_max_total_mb)
        text = (
            "🧹 پاک‌کردن لاگ‌ها\n"
            "━━━━━━━━━━━━━━\n"
            f"🗑️ فایل‌های حذف‌شده: {report['removed']}\n"
            f"💾 فضای آزادشده: {logguard.format_bytes(report['freed_bytes'])}\n"
            f"📁 باقی‌مانده: {report['files_left']} فایل، "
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
            text, reply_markup=await _admin_list_keyboard(admins),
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
        [_btn("🏆 شکارچی‌های برد", "lb:wins", emoji="crown"),
         _btn("🎰 پرقمارترین‌ها", "lb:games", emoji="wheel")],
        [_btn("🪙 میولدارها", "lb:rich", emoji="money"),
         _btn("💰 دل‌گنده‌ها", "lb:whales", emoji="diamond")],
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
    if settings.allowed_chat_id:
        return int(chat.id) == settings.allowed_chat_id
    return True


async def leaderboard_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«لیدربرد» — the leaderboard panel (group members + admins + owner)."""
    if not await _leaderboard_allowed(update):
        chat = update.effective_chat
        if chat is not None and getattr(chat, "type", None) == "private":
            await update.message.reply_text("⛔ لیدربرد فقط برای اعضای گروه و ادمین‌های باته.")
        return  # in a group: silent, the bot never talks to strangers
    if await db.is_banned(int(update.effective_user.id)):
        await update.message.reply_text(BANNED_TEXT)
        return
    if await _maintenance_blocked(update):
        await update.message.reply_text(MAINTENANCE_TEXT)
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
    if data == "lb:wins":
        rows = await db.leaderboard_winners()
        text = services.leaderboard_winners_text(rows)
    elif data == "lb:games":
        rows = await db.leaderboard_games()
        text = services.leaderboard_games_text(rows)
    elif data == "lb:rich":
        rows = await db.top_players()
        text = services.leaderboard_rich_text(rows)
    elif data == "lb:whales":
        rows = await db.leaderboard_whales()
        text = services.leaderboard_whales_text(rows)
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
}

def _profile_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn("🧾 تاریخچه", "prof:history"),
         _btn("🏦 تاریخچه بانک", "prof:bank_history")],
        [_btn("🎫 تیکت پشتیبانی", "prof:ticket")],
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
                         user: dict, message: str) -> None:
    ticket_id = await db.create_ticket(int(user["telegram_id"]), message)
    await update.message.reply_text(
        f"🎫 تیکتت ثبت شد 💎\nشماره تیکت: #{ticket_id}\n"
        "ادمین بررسی می‌کنه و جوابش همین‌جا برات میاد.")
    name = user.get("first_name") or user.get("username") or user["telegram_id"]
    note = (f"🎫 تیکت پشتیبانی جدید #{ticket_id}\n👤 {name} ({user['telegram_id']})\n"
            f"💬 {message}\n\nبرای جواب: پنل مدیریت ← 🎫 تیکت‌های پشتیبانی")
    targets = {settings.owner_id} | {int(a["telegram_id"]) for a in await db.list_admins()}
    for uid in targets:
        try:
            await context.bot.send_message(chat_id=uid, text=note)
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
        "🎫 تیکت پشتیبانی 💎\n━━━━━━━━━━━━━━\n"
        "مشکلت رو در جواب همین پیام بنویس و بفرست؛ ادمین جواب می‌ده.")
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
    await _create_ticket(update, context, user, msg.text.strip())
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
    label = services.game_label(game)
    _cmd, example, howto = MINI_GAMES[game]
    coin_side = None
    if game == "coin":
        sides = [w for w in parts if w in ("شیر", "خط")]
        coin_side = sides[0] if sides else None
        parts = [w for w in parts if w not in ("شیر", "خط")]
    if not parts or (game == "coin" and coin_side is None):
        await msg.reply_text(
            f"{label} 💎\n━━━━━━━━━━━━━━\n"
            f"برای ساخت میز بنویس: {example}\n"
            f"حداقل مبلغ شرط: {fmt(settings.min_entry)} میوپوینت\n"
            f"{howto}")
        return
    arg = _norm_digits(parts[0])
    amount = int(user["balance"]) if arg in ("همه", "all") else _parse_transfer_amount(parts[0])
    if amount is None:
        await msg.reply_text("❌ مبلغ رو عدد بفرست، مثلاً 5000000 یا 10م")
        return
    if amount < settings.min_entry:
        await msg.reply_text(f"{_min_entry_text()}\nحسابت: 💰 {fmt(int(user['balance']))}")
        return
    try:
        table = await db.create_table(
            update.effective_chat.id, int(user["telegram_id"]), "2", amount,
            game=game, coin_side=coin_side)
    except ValueError:
        await msg.reply_text("❌ موجودیت برای مبلغ شرط این میز کافی نیست.")
        return
    await _send_table(update, context, table)


# --- موجودی ------------------------------------------------------------------

async def balance_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = await _ensure_user(update)
    if user is None or update.message is None:
        return
    keyboard = InlineKeyboardMarkup([[
        _btn(f"💎 {fmt(int(user['balance']))} میو پوینت", "noop", emoji="diamond")
    ]])
    await update.message.reply_text(
        "💰 حسابت:", reply_markup=keyboard, entities=_ents("💰 حسابت:"))


async def daily_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = await _ensure_user(update)
    if user is None or update.message is None:
        return
    paid, balance = await db.claim_daily(int(user["telegram_id"]))
    if paid:
        dtext = (
            f"👑 جایزه روزانه گرفتی! +{fmt(settings.daily_bonus)} میوپوینت\n"
            f"حساب جدید: 💰 {fmt(balance)}"
        )
    else:
        dtext = (
            "⏳ جایزه روزانه رو امروز گرفتی، فردا دوباره بیا!\n"
            f"حساب: 💰 {fmt(balance)}"
        )
    await update.message.reply_text(dtext, entities=_ents(dtext))


# --- بانک --------------------------------------------------------------------

def _bank_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn("💰 شارژ حساب", "bank:deposit", style="primary", emoji="money"),
         _btn("💸 برداشت", "bank:withdraw", emoji="money")],
        [_btn("🏦 حساب من", "bank:change_account")],
        [_btn("📋 کپی شماره واسطه", "bank:copy")],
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
    amount = _parse_coin_amount(msg.text.strip())
    if amount is None:
        await msg.reply_text("❌ مبلغ برداشت رو درست بفرست، مثلاً 5000000 یا 10م")
        return True
    if amount < settings.min_entry:
        await msg.reply_text(
            f"❌ حداقل برداشت {fmt(settings.min_entry)} میوپوینت است.\n"
            "یه مبلغ بالاتر بفرست 👇")
        return True
    if amount > int(user["balance"]):
        await msg.reply_text(
            "❌ موجودیت برای این برداشت کافی نیست.\n"
            f"حسابت: 💰 {fmt(int(user['balance']))}")
        return True
    # Deduct NOW, atomically — if the balance dropped in the meantime
    # (e.g. the player joined a table), withdraw_deduct() returns None.
    # It also hands out the next sequential withdrawal number (#N)
    # in the same transaction, so a failed deduct never burns a number.
    result = await db.withdraw_deduct(user_id, amount)
    if result is None:
        await msg.reply_text(
            "❌ موجودیت برای این برداشت کافی نیست.\n"
            f"حسابت: 💰 {fmt(int(user['balance']))}")
        return True
    new_balance, withdraw_no = result
    await rds.get_redis().delete(f"bank_withdraw:{chat_id}:{user_id}")
    await msg.reply_text(
        f"✅ درخواست برداشت #{withdraw_no} ثبت شد.\n"
        f"💸 مبلغ برداشت: {fmt(amount)} میوپوینت\n"
        f"حساب جدیدت: 💰 {fmt(new_balance)}\n"
        "در حال بررسی توسط ادمین..."
    )
    return True


async def _bank_change_account_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Handle a reply to the change-account prompt with an account number.

    Added 2026-12-11 ~18:06 Tehran (Saeed: «تغییر شماره حساب» button).
    Same reply-to-panel pattern as the withdraw flow: the prompt message
    id is stored in Redis, and only a reply to that exact message counts.
    The number is the player's OWN registered account (e.g. the
    037663870937 in the reference Meowie screenshot) — digits only,
    1-12 digits (Saeed, 2026-12-11 ~18:09 — first exactly 12, then
    corrected to 1-12). It is saved via db.set_bank_account; it never
    touches
    the intermediary account (445566778899). Returns True if handled.
    """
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
    account = _norm_digits(msg.text.strip()).replace(" ", "").replace("-", "")
    if not re.fullmatch(r"\d{1,12}", account):
        await msg.reply_text(
            "❌ شماره حساب باید ۱ تا ۱۲ رقمی باشه، فقط عدد بفرست، مثلاً 037663870937")
        return True
    await db.set_bank_account(user_id, account)
    await rds.get_redis().delete(f"bank_change_account:{chat_id}:{user_id}")
    await msg.reply_text(
        # Generic on purpose: Saeed 2026-12-12 ~00:02 — the account
        # number must NOT appear in any bot text.
        "✅ شماره حسابت ثبت شد\n"
        "میوخل حواست باشه فقط ازین شماره حساب واریز انجام بدی. 😸"
    )
    return True


async def bank_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """`بانک` — deposit guide from the 12:11 screenshot (Meo Love Casino)."""
    await _ensure_user(update)
    if update.message is None:
        return
    btext = services.bank_text()
    await update.message.reply_text(
        btext, reply_markup=_bank_keyboard(), entities=_ents(btext)
    )


def _parse_deposit_receipt(panel_text: str) -> int | None:
    """Read the deposit amount off a Meowie card-to-card receipt.

    Saeed, 2026-12-12 ~17:08 Tehran: he deposited 20,000,000 via
    Meowie to the intermediary account, replied «ثبت تراکنش» to the
    receipt, and his casino balance stayed 10,000 — the old handler
    only sent the «در حال بررسی» text and never credited anything.
    A valid receipt must show: the intermediary account as the
    destination, a successful-transfer line, and the
    «مبلغ کارت به کارت» amount. Anything else returns None.
    """
    norm = panel_text.translate(FA_DIGITS)
    if settings.bank_account_number not in norm.replace(" ", ""):
        return None
    if "موفق" not in norm:  # «تراکنش موفقیت آمیز بود»
        return None
    for line in norm.splitlines():
        if "مبلغ کارت به کارت" in line or "مبلغ واریز" in line:
            m = re.search(r"(\d[\d,٬]*)", line)
            if m:
                amount = int(m.group(1).replace(",", "").replace("٬", ""))
                return amount if amount > 0 else None
    return None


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
    amount = None
    if (receipt is not None and receipt.text
            and receipt.from_user is not None and receipt.from_user.is_bot):
        amount = _parse_deposit_receipt(receipt.text)
    if amount is None or receipt is None:
        await msg.reply_text(
            services.REGISTER_TX_TEXT + "\n\n"
            "برای شارژ، روی رسید موفق کارت به کارت Meowie "
            "(همونی که شماره حساب مقصدش حساب واسطه‌ست) ریپلای بزن "
            "و بنویس: ثبت تراکنش"
        )
        return
    if amount < settings.min_entry:
        await msg.reply_text(
            f"❌ حداقل واریز {fmt(settings.min_entry)} میو پوینت است.")
        return
    new_balance = await db.claim_deposit(
        int(user["telegram_id"]), msg.chat_id, receipt.message_id, amount)
    if new_balance is None:
        await msg.reply_text("⚠️ این تراکنش قبلاً ثبت و شارژ شده.")
        return
    await msg.reply_text(
        "✅ واریزت ثبت و شارژ شد 💎\n"
        f"💰 مبلغ واریز: {fmt(amount)} میو پوینت\n"
        f"💎 موجودی جدیدت: {fmt(new_balance)} میو پوینت"
    )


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
            (labelled if ("حساب" in line or "کارت" in line)
             else plain).append(digits)
    pool = labelled or plain
    if not pool:
        return None
    return max(pool, key=len)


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
    if msg is None:
        return
    user = await _ensure_user(update)
    if user is None:
        return
    replied = msg.reply_to_message
    panel_text = ""
    if replied is not None:
        panel_text = replied.text or replied.caption or ""
    account = _account_from_panel(panel_text) if panel_text else None
    if account is None:
        await msg.reply_text(
            "❌ شماره حسابت رو از پنل بانک پیدا نکردم.\n\n"
            + services.CHANGE_ACCOUNT_GUIDE_TEXT)
        return
    await db.set_bank_account(int(user["telegram_id"]), account)
    # Saeed 2026-12-12 ~09:24: show the registering player's own
    # account number in the confirmation.
    await msg.reply_text(
        "✅ شماره حسابت ثبت شد\n"
        f"🏦 شماره حساب: {account}\n"
        "میوخل حواست باشه فقط ازین شماره حساب واریز انجام بدی. 😸")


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
        await msg.reply_text("❌ به بات نمی‌شه میو پوینت انتقال داد.")
        return
    if int(recipient.id) == int(sender.id):
        await msg.reply_text("❌ به خودت نمی‌تونی میو پوینت انتقال بدی.")
        return
    amount = _parse_transfer_amount(amount_raw)
    if amount is None:
        await msg.reply_text(
            "❌ مبلغ انتقال رو درست بفرست، مثلاً: انتقال میو پوینت 10م")
        return
    if amount < settings.transfer_min:
        await msg.reply_text(
            f"❌ حداقل انتقال {fmt(settings.transfer_min)} میوپوینت است.")
        return
    # Fee rounds UP (Saeed 2026-12-12 ~08:59 Tehran): even under
    # 10 coins the 10% fee must still be deducted, never 0 —
    # so 1-10 coins => 1 coin fee, 11-20 => 2, and so on.
    fee = max(1, -(-amount * settings.transfer_fee_percent // 100)) \
        if settings.transfer_fee_percent > 0 else 0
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
            f"حسابت: 💰 {fmt(balance)}")
        return
    sender_balance, _recipient_balance = result
    name = recipient.first_name or recipient.username or str(recipient.id)
    text = services.transfer_done_text(name, amount, fee, total, sender_balance)
    await msg.reply_text(text, entities=_ents(text))


def _min_entry_text() -> str:
    return f"❌ حداقل مبلغ شرط {fmt(settings.min_entry)} میوپوینت است."


def _menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn("🎰 چرخ شانس", "wheel:open", style="primary", emoji="wheel")],
        [_btn("🎲 تاس", "game:dice"), _btn("🎳 بولینگ", "game:bowling")],
        [_btn("🏀 بسکتبال", "game:basketball"), _btn("🎯 دارت", "game:dart")],
        [_btn("👤 پروفایل", "prof:show"), _btn("🧾 تاریخچه", "prof:history")],
    ])


def _setup_keyboard(draft: dict | None = None) -> InlineKeyboardMarkup:
    if draft and draft.get("awaiting") == "count":
        return InlineKeyboardMarkup([[
            _btn("⚔️ دوئل", "wheel:count:2", emoji="swords"),
            _btn("⚔️ سه‌نفره", "wheel:count:3", emoji="swords"),
            _btn("⚔️ تیمی ۲ به ۲", "wheel:count:2v2", emoji="swords"),
        ]])
    return InlineKeyboardMarkup([
        [_btn("💸 مبلغ شرط", "wheel:amount", emoji="money")],
        [_btn("⚔️ حریف‌ها", "wheel:count", emoji="swords")],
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
        await context.bot.send_message(chat_id=chat_id, text=_min_entry_text())
        return False
    try:
        table = await db.create_table(
            chat_id, user_id, mode, int(entry), draft.get("panel_message_id"))
    except ValueError as exc:
        if str(exc) == "below_min_entry":
            await context.bot.send_message(chat_id=chat_id, text=_min_entry_text())
        else:
            await context.bot.send_message(
                chat_id=chat_id,
                text="❌ موجودیت برای مبلغ شرط این میز کافی نیست.")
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
        await msg.reply_text("❌ مبلغ رو درست بفرست، مثلاً 5000000 یا 10م یا 10m")
        return True
    if amount < settings.min_entry:
        await msg.reply_text(
            f"{_min_entry_text()}\nیه مبلغ بالاتر بفرست 👇")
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
        await msg.reply_text(
            services.MENU_TEXT, reply_markup=_menu_keyboard(),
            entities=_ents(services.MENU_TEXT))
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
                "❌ مبلغ رو درست بفرست، مثلاً `قمار 5000000` یا `قمار 10م` یا `قمار 10m`")
            return
    if amount < settings.min_entry:
        await msg.reply_text(
            f"{_min_entry_text()}\nحسابت: 💰 {fmt(int(user['balance']))}")
        return
    try:
        table = await db.create_table(chat_id, user_id, "2", amount)
    except ValueError as exc:
        if str(exc) == "below_min_entry":
            await msg.reply_text(_min_entry_text())
        else:
            await msg.reply_text("❌ موجودیت برای مبلغ شرط این میز کافی نیست.")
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

    if await _rate_limited(user_id, f"cb:{data.split(':')[0]}"):
        await query.answer("⏳ یه لحظه صبر کن...")
        return

    # --- admin panel ---
    if data.startswith("admin:"):
        await _on_admin_callback(update, context, query, data)
        return

    # --- maintenance: game/bank buttons stop for everyone but admins ---
    if await _maintenance_blocked(update):
        await query.answer("🔧 بات در حال تعمیر است.", show_alert=True)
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

    # --- bank ---
    if data == "bank:copy":
        # Telegram has no real "copy to clipboard" inline button, so the
        # number is sent as its own message — the user long-presses it
        # to copy. The alert also shows it.
        await query.answer(
            f"شماره حساب واسطه:\n{settings.bank_account_number}", show_alert=True
        )
        await context.bot.send_message(
            chat_id=chat_id, text=settings.bank_account_number
        )
        return

    if data == "bank:deposit":
        await query.answer()
        await query.edit_message_text(
            "💰 شارژ حساب 💎\n\n"
            f"💳 شماره حساب واسطه: {settings.bank_account_number}\n"
            "💰 حداقل واریز میو پوینت 5000000 میو پوینت میباشد لطفا کمتر از این مبلغ واریز نکنید.\n\n"
            "داخل همین گروه بنویس: بانک میویی\n"
            "1️⃣ روی دکمه «کارت به کارت میویی» بزن.\n"
            "2️⃣ مبلغ و شماره حساب بانک کازینو رو بفرست.\n"
            "3️⃣ اطلاعات رو بررسی و واریز رو تایید کن.\n"
            "4️⃣ اگر شارژ نشد، روی رسید تراکنش موفق یا پنل "
            "تراکنش‌های اخیر ریپلای بزن و ثبت تراکنش بفرست.",
            reply_markup=_bank_keyboard(),
        )
        return

    if data == "bank:withdraw":
        await query.answer()
        fee = await db.get_withdraw_fee()
        msg = await context.bot.send_message(
            chat_id=chat_id,
            text="💸 برداشت 💎\n\n"
                 "مبلغ برداشت رو در جواب همین پیام بفرست.\n"
                 f"حداقل برداشت: {fmt(settings.min_entry)} میوپوینت\n"
                 f"💸 کارمزد برداشت: {services.fee_display(fee)}\n"
                 f"حسابت: 💰 {fmt(int(user['balance']))}",
        )
        await rds.get_redis().set(
            f"bank_withdraw:{chat_id}:{user_id}",
            json.dumps({"panel_message_id": msg.message_id}),
            ex=settings.table_ttl_seconds,
        )
        return

    if data == "bank:change_account":
        # Screenshot 2026-12-12 ~09:18: «راهنمای تغییر حساب بانک
        # میویی» panel with a red «بازگشت» button. The number is
        # never typed by hand and never shown — it is read off the
        # «بانک میویی» panel when the player replies «ثبت حساب» etc.
        await query.answer()
        await query.edit_message_text(
            services.CHANGE_ACCOUNT_GUIDE_TEXT,
            reply_markup=InlineKeyboardMarkup(
                [[_btn("بازگشت", "bank:guide_back", style="danger")]]),
        )
        return

    if data == "bank:guide_back":
        await query.answer()
        btext = services.bank_text()
        await query.edit_message_text(
            btext, reply_markup=_bank_keyboard(), entities=_ents(btext))
        return

    if data == "bank:back":
        await query.edit_message_text(
            services.MENU_TEXT, reply_markup=_menu_keyboard()
        )
        await query.answer()
        return

    # --- profile / history / ticket / mini games ---
    if data.startswith("prof:") or data.startswith("game:"):
        await query.answer()
        if data == "prof:show":
            stats = await db.profile_stats(user_id)
            text = services.profile_text(stats)
            await context.bot.send_message(
                chat_id=chat_id, text=text, reply_markup=_profile_keyboard(),
                entities=_ents(text))
        elif data in ("prof:history", "prof:bank_history"):
            rows = await db.user_history(user_id, bank_only=data == "prof:bank_history")
            text = services.history_text(rows, bank_only=data == "prof:bank_history")
            await context.bot.send_message(chat_id=chat_id, text=text,
                                           entities=_ents(text))
        elif data == "prof:ticket":
            msg = await context.bot.send_message(
                chat_id=chat_id,
                text="🎫 تیکت پشتیبانی 💎\n━━━━━━━━━━━━━━\n"
                     "مشکلت رو در جواب همین پیام بنویس و بفرست؛ ادمین جواب می‌ده.")
            await rds.get_redis().set(
                f"support_ticket:{chat_id}:{user_id}",
                json.dumps({"panel_message_id": msg.message_id}),
                ex=settings.table_ttl_seconds)
        elif data.startswith("game:") and data[5:] in MINI_GAMES:
            game = data[5:]
            _cmd, example, howto = MINI_GAMES[game]
            text = (f"{services.game_label(game)} 💎\n━━━━━━━━━━━━━━\n"
                    f"برای ساخت میز بنویس: {example}\n"
                    f"حداقل مبلغ شرط: {fmt(settings.min_entry)} میوپوینت\n"
                    f"{howto}")
            await context.bot.send_message(chat_id=chat_id, text=text,
                                           entities=_ents(text))
        return

    # --- wheel setup ---
    if data == "wheel:open":
        draft = {"entry": None, "mode": None, "panel_message_id": query.message.message_id,
                 "awaiting": None}
        await rds.save_setup(chat_id, user_id, draft)
        await query.edit_message_text(
            services.setup_text(None, None, None), reply_markup=_setup_keyboard()
        )
        await query.answer()
        return

    if data == "wheel:amount":
        draft = await rds.set_awaiting(chat_id, user_id, "amount")
        await _edit_setup(context, chat_id, draft or {})
        await query.answer("مبلغ رو در جواب همین پنل بفرست 👇")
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
        await _on_join(update, context, user, data.split(":")[-1])
        return
    if data.startswith("table:cancel:"):
        await _on_cancel(update, context, user, data.split(":")[-1])
        return

    await query.answer()


async def _send_table(update: Update, context: ContextTypes.DEFAULT_TYPE, table: dict) -> None:
    text = await services.table_text(table)
    keyboard = InlineKeyboardMarkup([
        [_btn("🔥 بشین سر میز", f"table:join:{table['id']}", style="primary", emoji="fire")],
        [_btn("⛔ بستن میز", f"table:cancel:{table['id']}", style="danger")],
    ])
    msg = await context.bot.send_message(
        chat_id=table["chat_id"], text=text, reply_markup=keyboard,
        entities=_ents(text),
    )
    await db.set_table_message(table["id"], msg.message_id)


async def _refresh_table(context: ContextTypes.DEFAULT_TYPE, table: dict) -> None:
    if not table.get("table_message_id"):
        return
    players = await db.get_players(table["id"])
    need = await db.required_players(table["mode"])
    keyboard = None
    if table["status"] == "open":
        keyboard = InlineKeyboardMarkup([
            [_btn("🔥 بشین سر میز",
                                  f"table:join:{table['id']}", style="primary", emoji="fire")],
            [_btn("⛔ بستن میز", f"table:cancel:{table['id']}", style="danger")],
        ])
    elif table["status"] == "playing":
        # No spin button: the spin IS replying to this message with 🎰.
        keyboard = None
    ttext = await services.table_text(table)
    try:
        await context.bot.edit_message_text(
            chat_id=table["chat_id"], message_id=table["table_message_id"],
            text=ttext, reply_markup=keyboard, entities=_ents(ttext),
        )
    except Exception:
        pass


async def _on_join(update: Update, context: ContextTypes.DEFAULT_TYPE,
                   user: dict, table_id: str) -> None:
    query = update.callback_query
    user_id = int(user["telegram_id"])
    async with rds.user_lock(user_id):
        ok, reason = await db.join_table(table_id, user_id)
    table = await db.get_table(table_id)
    if table is None:
        await query.answer("❌ این میز دیگه وجود نداره.", show_alert=True)
        return
    if not ok:
        messages = {
            "not_open": "❌ این میز دیگه باز نیست.",
            "expired": "⏰ مهلت این میز تموم شد.",
            "already_joined": "تو قبلاً تو این میزی!",
            "full": "❌ میز پر شده.",
            "insufficient_balance": "❌ موجودیت برای مبلغ شرط این میز کافی نیست.",
            "not_found": "❌ این میز پیدا نشد.",
        }
        await query.answer(messages.get(reason, "❌ نمی‌تونی جوین بشی."), show_alert=True)
        return
    await query.answer("✅ به میز پیوستی!")
    # If the table just filled up, the game starts.
    table = await db.get_table(table_id)
    await _refresh_table(context, table)
    if table["status"] == "playing":
        game = table.get("game") or "wheel"
        if game == "coin":
            await _flip_coin(context, table)
            return
        emoji = services.GAME_EMOJI.get(game, "🎰")
        gtext = (
            f"🔥 بازی شروع شد! هر بازیکن فقط یک بار {emoji} می‌اندازه:\n"
            f"در جواب همین پیام میز، ایموجی {emoji} رو بفرست. "
            "امتیاز بزرگ‌تر برنده است."
            if game != "wheel" else
            "🔥 بازی شروع شد! هر بازیکن فقط یک بار چرخ رو می‌چرخونه:\n"
            "در جواب همین پیام میز، ایموجی 🎰 رو بفرست."
        )
        await context.bot.send_message(
            chat_id=table["chat_id"], text=gtext, entities=_ents(gtext),
        )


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
    result = secrets.choice(["شیر", "خط"])
    for i, p in enumerate(players):
        side = creator_side if i == 0 else (
            "خط" if creator_side == "شیر" else "شیر")
        won = side == result
        await db.set_player_score(
            table["id"], int(p["user_id"]), 1 if won else 0,
            {"game": "coin", "side": side, "result": result,
             "score": 1 if won else 0, "symbols_text": f"🪙 {result}"})
    ftext = f"🪙 سکه چرخید... اومد: {result}!"
    await context.bot.send_message(
        chat_id=table["chat_id"], text=ftext, entities=_ents(ftext))
    players = await db.get_players(table["id"])
    await _refresh_table(context, await db.get_table(table["id"]))
    await _finish_game(context, table, players)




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
    if not await _player_allowed(update):
        return
    if msg.dice.emoji not in services.GAME_EMOJI.values():
        return
    if msg.reply_to_message is None:
        return
    # Banned users cannot spin.
    if await db.is_banned(int(update.effective_user.id)):
        await msg.reply_text(BANNED_TEXT)
        return
    # Maintenance mode: no spins for anyone but admins.
    if await _maintenance_blocked(update):
        await msg.reply_text(MAINTENANCE_TEXT)
        return
    user = await _ensure_user(update)
    user_id = int(user["telegram_id"])
    chat_id = update.effective_chat.id
    table_message_id = msg.reply_to_message.message_id
    table = await db.get_table_by_message(chat_id, table_message_id)
    if table is None or table["status"] != "playing":
        return
    game = table.get("game") or "wheel"
    if services.GAME_EMOJI.get(game) != msg.dice.emoji:
        return  # each table only accepts its own game emoji
    table_id = table["id"]
    players = await db.get_players(table_id)
    me = next((p for p in players if int(p["user_id"]) == user_id), None)
    if me is None:
        return  # not a player at this table — ignore
    if len(me["rounds"]) >= ROUNDS_PER_PLAYER:
        emoji = services.GAME_EMOJI.get(game, "🎰")
        await msg.reply_text(f"تو قبلاً بازی کردی! {emoji}")
        return
    if game != "wheel":
        # Telegram dice value is the score (🎲/🎯/🎳 1-6, 🏀 1-5).
        value = int(msg.dice.value)
        emoji = services.GAME_EMOJI[game]
        score = value
        symbols_text = f"{emoji} {value}"
        stext = f"{emoji} امتیاز تو: {value}"
        async with rds.user_lock(user_id):
            await db.set_player_score(
                table_id, user_id, score,
                {"game": game, "value": value, "score": score,
                 "symbols_text": symbols_text})
    else:
        result = spin_result(int(msg.dice.value))
        async with rds.user_lock(user_id):
            updated = await services.play_one_spin(table_id, user_id, int(msg.dice.value))
        if updated is None:
            return
        stext = f"🎰 {result['symbols_text']} — امتیاز تو: {result['score']}"
    await msg.reply_text(stext, entities=_ents(stext))
    table = await db.get_table(table_id)
    players = await db.get_players(table_id)
    await _refresh_table(context, table)
    if services.all_spins_done(players):
        await _finish_game(context, table, players)


async def _finish_game(context: ContextTypes.DEFAULT_TYPE, table: dict,
                       players: list[dict]) -> None:
    """Pay the winner(s) 90% of the pot (10% commission) and announce.

    Winner = highest slot score (dice value 1-64). Tie: NO sudden
    death, NO re-spin — the entry amount is refunded to every
    player (Saeed, 2026-12-11 12:36 Tehran).
    """
    from .wheel import decide_winner
    winners = decide_winner(players, table["mode"])
    is_full_tie = table["mode"] == "2v2" and len(winners) == len(players)

    def _score_text(p: dict) -> str:
        rounds = p["rounds"]
        if rounds and isinstance(rounds[0], dict):
            return (f"{p['total_score']} امتیاز "
                    f"({rounds[0].get('symbols_text', '')})")
        return f"{p['total_score']} امتیاز"

    if (len(winners) > 1 and table["mode"] != "2v2") or is_full_tie:
        entry = int(table["entry_amount"])
        await db.refund_table(table["id"])
        await db.set_table_status(table["id"], "finished")
        all_names = await services._names([int(p["user_id"]) for p in players])
        score_lines = "\n".join(
            f"• {all_names.get(int(p['user_id']), '?')}: {_score_text(p)}"
            for p in players
        )
        ttext = (
            "⚖️ مساوی!\n"
            f"{score_lines}\n"
            f"💰 مبلغ شرط ({fmt(entry)} میوپوینت) به همه بازیکنان برگشت."
        )
        await context.bot.send_message(
            chat_id=table["chat_id"], text=ttext, entities=_ents(ttext),
        )
        await _refresh_table(context, await db.get_table(table["id"]))
        return
    winners, amount_each, commission = await services.finish_table(table)
    all_names = await services._names([int(p["user_id"]) for p in players])
    winner_names = " و ".join(
        all_names.get(int(w["user_id"]), "?") for w in winners
    )
    losers = [p for p in players if p not in winners]
    loser_names = " و ".join(
        all_names.get(int(p["user_id"]), "?") for p in losers
    ) if losers else "—"

    score_lines = "\n".join(
        f"• {all_names.get(int(p['user_id']), '?')}: {_score_text(p)}"
        for p in players
    )
    wtext = (
        f"👑 قهرمان میز: {winner_names}\n"
        f"💀 بازنده: {loser_names}\n"
        f"👑 جایزه: {fmt(amount_each)} میوپوینت برای هر برنده\n"
        f"💼 کارمزد میز: {fmt(commission)} میوپوینت\n"
        f"{score_lines}"
    )
    await context.bot.send_message(
        chat_id=table["chat_id"], text=wtext, entities=_ents(wtext),
    )
    await _refresh_table(context, await db.get_table(table["id"]))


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
    if table["status"] != "open":
        await query.answer("❌ بازی شروع شده، دیگه نمی‌شه لغو کرد.", show_alert=True)
        return
    await db.refund_table(table_id)
    await db.set_table_status(table_id, "cancelled")
    try:
        await context.bot.edit_message_text(
            chat_id=table["chat_id"], message_id=table["table_message_id"],
            text="🚫 این میز بسته شد و مبلغ شرط همه برگشت.",
        )
    except Exception:
        pass
    await query.answer("میز لغو شد، ورودی برگشت.")


# --- generic text router -------------------------------------------------------

async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Route plain group text. Reply-to-panel amounts are checked first."""
    msg = update.message
    if msg is None or not msg.text:
        return
    text = msg.text.strip()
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
    if await _admin_ticket_reply(update, context):
        return
    if not await _player_allowed(update):
        return
    # Maintenance mode: game/bank commands stop for everyone but
    # admins (admin commands above already passed through).
    if await _maintenance_blocked(update):
        await msg.reply_text(MAINTENANCE_TEXT)
        return
    # Banned users cannot play, join or use the bank at all. (Admin
    # panel flows above already returned, so a banned admin can
    # still work in the panel.)
    user = update.effective_user
    if user is not None and await db.is_banned(int(user.id)):
        await msg.reply_text(BANNED_TEXT)
        return
    if await _bank_change_account_reply(update, context):
        return
    if await _bank_withdraw_reply(update, context):
        return
    if await panel_reply(update, context):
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
        )
        return
    if text in ("پروفایل", "پروف"):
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
    elif text == "موجودی":
        await balance_cmd(update, context)
    elif _wrong in ("بانک", "بانک میویی"):
        # Saeed 2026-12-12: «بانک میویی» is an alias for «بانک» —
        # both bring up the same bank panel.
        await bank_cmd(update, context)
    elif text == "ثبت تراکنش":
        await register_tx_cmd(update, context)
    elif " ".join(text.split()).replace("ي", "ی").replace("ك", "ک") \
            in services.REGISTER_ACCOUNT_COMMANDS:
        # «ثبت حساب»/«ثبت حساب میویی»/«ثبت کارت میویی» replied to the
        # «بانک میویی» panel — number read off the panel (2026-12-12).
        await register_account_cmd(update, context)
    elif text in ("جایزه روزانه", "جایزه"):
        await daily_cmd(update, context)
    elif (transfer_match := _TRANSFER_RE.match(text)) is not None:
        # «انتقال میو پوینت 10م» replied to the recipient (Saeed,
        # 2026-12-12) — min 1 coin, 10% fee on top to sender.
        await transfer_cmd(update, context, transfer_match.group(1))
    elif text.startswith("قمار") or text.startswith("کازینو"):
        # Saeed, 2026-12-11 ~23:48 Tehran: BOTH «قمار» and
        # «کازینو» open a table, exactly alike — menu, amount
        # shortcut and «همه». This settles the old open question
        # about removing the «کازینو» alias: NO, keep it. The
        # «میو کازینو» / «کازینو میویی» redirect above still
        # catches the bot's NAME first, so only bare «کازینو»
        # (and its amount variants) reach here.
        await qamar_cmd(update, context)
    # Anything else: ignore (group chat noise).
