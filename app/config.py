"""Configuration from environment variables. No secrets are hard-coded."""
from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    bot_token: str = os.getenv("BOT_TOKEN", "")
    webhook_url: str = os.getenv("WEBHOOK_URL", "").rstrip("/")
    webhook_secret: str = os.getenv("WEBHOOK_SECRET", "")
    webhook_path: str = os.getenv("WEBHOOK_PATH", "/webhook")
    host: str = os.getenv("HOST", "0.0.0.0")
    port: int = _int("PORT", 8080)
    database_url: str = os.getenv(
        "DATABASE_URL", "postgresql://meo:meo-secret@localhost:5432/meo_casino"
    )
    redis_url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    start_balance: int = _int("START_BALANCE", 10_000)
    daily_bonus: int = _int("DAILY_BONUS", 5_000)
    daily_cooldown_hours: int = _int("DAILY_COOLDOWN_HOURS", 24)
    table_ttl_seconds: int = _int("TABLE_TTL_SECONDS", 300)
    # Minimum entry, set by Saeed 2026-12-11: 5,000,000 میو پوینت.
    # Applies to every entry path (setup panel, `قمار <amount>`,
    # `قمار همه`, `کازینو`) — enforced in handlers + db.create_table.
    min_entry: int = _int("MIN_ENTRY", 5_000_000)
    # NO maximum entry (Saeed, 2026-12-11): 5,000,000 to infinity —
    # any amount >= min_entry creates a table. The only real limit
    # is the player's balance (Postgres BIGINT), checked atomically
    # in db.create_table / join_table as insufficient_balance.
    # There is deliberately no MAX_ENTRY setting anymore.
    # Payout split, from the finished-game screenshot:
    # winner 90%, commission («حق واسطه») 10% of the pot.
    commission_percent: int = _int("COMMISSION_PERCENT", 10)
    # میو پوینت transfer between players (Saeed, 2026-12-12 ~08:48
    # Tehran, from a Meo Love Casino screenshot): reply to the
    # recipient's message with «انتقال میو پوینت 10م» (10م =
    # 10,000,000). Minimum transfer was 1,000,000; Saeed lowered it
    # 2026-12-12 ~08:56 Tehran to 1 coin («از ۱ سکه تا بی‌نهایت») —
    # no upper limit. A 10% fee
    # is charged ON TOP to the sender, the recipient gets the full
    # amount (screenshot: 10,000,000 + 1,000,000 fee = 11,000,000
    # deducted from the sender).
    transfer_min: int = _int("TRANSFER_MIN", 1)
    transfer_fee_percent: int = _int("TRANSFER_FEE_PERCENT", 10)
    # Withdrawal fee + «واریز بدون بازی» penalty: Saeed set the
    # withdrawal fee on 2026-12-12 ~00:20 Tehran — FIXED at 200,000
    # میو پوینت for every withdrawal («کارمزد برداشت ثابته، تو کارمزد
    # برداشت رو بزار ۲۰۰۰۰۰ میو پوینت»), so it defaults to "200000"
    # here. The «واریز بدون بازی» penalty was 10% (Saeed,
    # 2026-12-12 ~09:00 Tehran), then Saeed zeroed it on
    # 2026-12-12 ~13:22 Tehran («خسارت واریز بدون بازی رو هم صفر
    # کن») — so it defaults to "0" here: no penalty. Values
    # are raw strings —
    # a fixed amount in میو پوینت (e.g. "200000") or a percent
    # (e.g. "1%"). Settable two ways: env vars here, or from the
    # /admin panel («⚙️ کارمزد برداشت») which stores them in
    # bot_settings (db.get_withdraw_fee / db.get_no_play_penalty)
    # and wins over env.
    withdraw_fee: str = os.getenv("WITHDRAW_FEE", "200000")
    no_play_penalty: str = os.getenv("NO_PLAY_PENALTY", "0")
    # Log guardian (Saeed, 2026-12-11 ~21:16 Tehran): a watchdog
    # auto-deletes old bot logs so the host's disk never fills up.
    # LOG_DIR is the bot's own log dir (./logs by default, mounted
    # as a volume in docker-compose.yml); the watchdog ONLY ever
    # touches files named bot.log* inside it — never the DB, code,
    # or anything else. LOG_RETENTION_DAYS: rotated logs older than
    # this are deleted; LOG_MAX_TOTAL_MB: if the dir is still over
    # this, the oldest rotated logs go first until it fits.
    log_dir: str = os.getenv("LOG_DIR", "logs")
    log_retention_days: int = _int("LOG_RETENTION_DAYS", 7)
    log_max_total_mb: int = _int("LOG_MAX_TOTAL_MB", 50)
    # Owner + allowed group (Saeed, 2026-12-11 ~18:11 Tehran):
    # «این بات فقط باید تو گپ خودم جواب بده، مالک فقط خودم باشم».
    # OWNER_ID is Saeed's Telegram user id — 5842574486, from his
    # messages to @imMuse_ai_bot (username Virus6, display name
    # Saeed Savaki). Only he is the owner; in a private chat the bot
    # answers only him. Group members in the allowed group can still
    # play (موجودی / قمار / بانک) — the owner rule is about who owns
    # the bot and where it works, not about who can play.
    owner_id: int = _int("OWNER_ID", 5842574486)
    # ALLOWED_CHAT_ID is the Telegram id of Saeed's own group,
    # «Meowie Gap» (Saeed, 2026-12-11 ~18:27 Tehran).
    # Saeed copied 3884978618 from the group profile in Telegram
    # Plus on 2026-12-11 ~18:25 Tehran — that is the bare
    # 10-digit id; the Bot API id adds the -100 supergroup
    # prefix: -1003884978618. Once set, the bot silently ignores
    # every other group/chat — it does not reply there at all.
    allowed_chat_id: int = _int("ALLOWED_CHAT_ID", -1003884978618)
    # Intermediary account shown in the «بانک» deposit guide.
    # Reference screenshot showed 864932348810; Saeed asked
    # 2026-12-11 to use 445566778899 instead in the clone.
    # The bank itself (card-to-card, interest, recent transactions)
    # lives in the separate Meowie bot (../meowie-bank-bot/) since
    # Saeed decided 2026-12-11: «بانک جدا باشه (Meowie جدا)».
    bank_account_number: str = os.getenv("BANK_ACCOUNT_NUMBER", "445566778899")
    # Premium (custom) emojis — Bot API 9.4 (2026-02-09). A bot may
    # use custom emoji in messages it sends directly to private /
    # group / supergroup chats, and as button icons
    # (InlineKeyboardButton.icon_custom_emoji_id), IF the bot's
    # owner has Telegram Premium — Saeed does, and he is the
    # owner of @Savakicasinobot. Each value is the long numeric
    # custom_emoji_id of ONE specific premium emoji (from a message
    # containing it, or from getStickerSet on its pack) — it can
    # NEVER be guessed or derived from a pack name / link.
    # Filled 2026-12-11 ~19:03 Tehran from the 7 packs Saeed sent
    # to @imMuse_ai_bot (t.me/addemoji/OutlineEmoji,
    # DecorationEmojiPack, CrayonsEmoji, ColorfulFontEmoji,
    # BirthdayCollection, Hamid_SoLo, NewsEmoji), read with
    # getStickerSet; thumbnails were viewed to pick the variant.
    # UPDATED 2026-12-11 ~20:40 Tehran from Saeed's 2 new packs
    # (MeowieQ, MeowieeeQ — «ایموجی بهتر بزن»): they finally hold
    # the two missing real emojis, verified by viewing the
    # downloaded thumbnails — wheel is now a REAL 🎰 slot machine
    # (red/gold machine with reels + lever) and swords are REAL
    # crossed ⚔️ (two silver swords). Fire/crown/money were NOT
    # switched to the new packs: their MeowieQ/MeowieeeQ variants
    # are the same artwork as the current picks (the MeowieeeQ 🔥
    # and the MeowieQ 👑 thumbnails are pixel-identical to the
    # NewsEmoji 🔥 and BirthdayCollection 👑 already wired), so
    # switching would change nothing visible.
    # SPADE → DIAMOND (Saeed, 2026-12-11 ~21:00 Tehran): Saeed
    # chose 💎 diamond to replace ♠️ spade as the suit symbol.
    # The diamond is 5929272673627546181 from MeowieeeQ — a clean
    # classic blue faceted gem (thumbnail viewed 2026-12-11
    # ~21:05 Tehran). The other MeowieeeQ 💎 entries were NOT used:
    # two are TikTok/X logos in shields, one is pink, one is
    # multicolour, one is a small gem with a grey blob. There is
    # still NO ♠️ spade in ANY of the 9 packs, so the spade slot
    # is gone entirely — 💎 is the suit symbol now. The 🖤 in
    # DecorationEmojiPack is a notification bubble with a heart,
    # not a spade, so it is not used. The 🪙 in Hamid_SoLo are
    # TRON logos, and the 💸 in NewsEmoji is a € sign — neither
    # is used.
    emoji_wheel: str = os.getenv("EMOJI_WHEEL", "5875360259853263196")
    emoji_diamond: str = os.getenv("EMOJI_DIAMOND", "5929272673627546181")
    emoji_fire: str = os.getenv("EMOJI_FIRE", "5424972470023104089")
    emoji_crown: str = os.getenv("EMOJI_CROWN", "5433758796289685818")
    emoji_money: str = os.getenv("EMOJI_MONEY", "5224257782013769471")
    emoji_swords: str = os.getenv("EMOJI_SWORDS", "5960625586995994541")
    # Coin for the «🪙 شیر یا خط» button — Saeed sent this exact
    # premium emoji to @imMuse_ai_bot 2026-12-12 ~09:53 Tehran
    # («اینو بزار برای دکمه شیر یا خط», custom_emoji entity).
    emoji_coin: str = os.getenv("EMOJI_COIN", "5388774339623540025")


def premium_emoji_id(name: str) -> str | None:
    """Custom emoji id for a concept, or None when not configured.

    ``name`` is one of the EMOJI_* keys above (wheel, diamond, fire,
    crown, money, swords, coin). Never invent an id — an empty setting
    means the plain unicode emoji stays.
    """
    value = getattr(settings, f"emoji_{name}", "") or ""
    return value.strip() or None


settings = Settings()


def fmt(n: int) -> str:
    """Format a balance the way the reference bot does: 1,046,000,000."""
    return f"{n:,}"
