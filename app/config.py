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


# Saeed 2026-12-31: the casino moved AGAIN, to group
# -1005798860911 (bare id 5798860911, the Bot API id adds the
# -100 supergroup prefix). ONLY this group works now; both
# previous groups (-1003428114847 and the old «Meowie Gap»
# -1003884978618) are silent. This is the code default, so the
# host env needs no change: a stale ALLOWED_CHAT_ID or
# ALLOWED_CHAT_IDS still pointing at either previous group is
# migrated to the new one automatically. ALLOWED_CHAT_IDS
# (comma-separated), when set, replaces the list (known old ids
# inside it migrate too); ALLOWED_CHAT_ID=0 (or an
# ALLOWED_CHAT_IDS of 0) means no group lock at all.
NEW_GROUP_CHAT_ID = -1005798860911
OLD_GROUP_CHAT_IDS = (-1003428114847, -1003884978618)
# Bare forms (no -100 prefix) of the known groups, as copied
# from a group profile, migrate/normalise the same way.
_BARE_TO_FULL = {
    5798860911: NEW_GROUP_CHAT_ID,
    3428114847: NEW_GROUP_CHAT_ID,
    3884978618: NEW_GROUP_CHAT_ID,
}


def _allowed_chat_ids() -> tuple[int, ...]:
    raw_ids = os.getenv("ALLOWED_CHAT_IDS", "").strip()
    if raw_ids:
        ids = []
        for part in raw_ids.split(","):
            part = part.strip()
            if not part:
                continue
            try:
                ids.append(int(part))
            except ValueError:
                continue
        if not ids or ids == [0]:
            return ()
        migrated = [
            NEW_GROUP_CHAT_ID
            if i in OLD_GROUP_CHAT_IDS or i in _BARE_TO_FULL
            else i
            for i in ids
        ]
        return tuple(dict.fromkeys(migrated))
    raw = os.getenv("ALLOWED_CHAT_ID")
    if raw is None or not raw.strip():
        return (NEW_GROUP_CHAT_ID,)
    try:
        value = int(raw.strip())
    except ValueError:
        return (NEW_GROUP_CHAT_ID,)
    if value == 0:
        return ()
    if value in OLD_GROUP_CHAT_IDS or value in _BARE_TO_FULL:
        return (NEW_GROUP_CHAT_ID,)
    return (value,)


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
    # Starting balance is ZERO for every user (Saeed, 2026-12-12
    # ~17:18 Tehran: «اون ۱۰ هزارتارو برای هیچ کاربری تو موجودیش
    # نیاره و موجودی اولیه کاربر صفر باشه»). Deliberately NOT read
    # from env anymore: an old START_BALANCE=10000 left on the host
    # (Railway) must not resurrect the 10,000 seed.
    start_balance: int = 0
    # Daily bonus removed entirely (Saeed, 2026-12-14: «مگه نگفتم
    # جایزه روزانه پاک کنی») — no DAILY_BONUS setting anymore.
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
    commission_percent: int = min(100, max(0, _int("COMMISSION_PERCENT", 10)))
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
    transfer_fee_percent: int = min(100, max(0, _int("TRANSFER_FEE_PERCENT", 10)))
    # Withdrawal fee: FIXED at 250,000 میو پوینت for every
    # withdrawal (Saeed, 2026-12-17 ~15:51 Tehran: the fee is
    # 250,000 everywhere, no other value anywhere). Not settable
    # via env or the admin panel — db.get_withdraw_fee and
    # rules.withdraw_fee_amount enforce the same fixed value.
    withdraw_fee: str = "250000"
    # Log guardian (Saeed, 2026-12-11 ~21:16 Tehran): a watchdog
    # auto-deletes old bot logs so the host's disk never fills up.
    # LOG_DIR is the bot's own log dir (./logs by default, mounted
    # as a volume in docker-compose.yml); the watchdog ONLY ever
    # touches files named bot.log* inside it — never the DB, code,
    # or anything else. LOG_RETENTION_DAYS: rotated logs older than
    # this are deleted; LOG_MAX_TOTAL_MB: if the dir is still over
    # this, the oldest rotated logs go first until it fits.
    # Daily logical DB backup (2026-12-14, app/backup.py): gzipped
    # JSON dump of all tables; empty BACKUP_DIR disables it.
    backup_dir: str = os.getenv("BACKUP_DIR", "backups")
    backup_keep: int = _int("BACKUP_KEEP", 7)
    backup_interval_hours: int = _int("BACKUP_INTERVAL_HOURS", 24)
    # Send the backup file to the owner's PV at most this often
    # (Saeed, 2026-12-15: every 10 hours, not daily, not per deploy).
    backup_send_interval_hours: int = _int(
        "BACKUP_SEND_INTERVAL_HOURS", 10)
    # Auto-send every backup file to the owner's Telegram private
    # chat (Saeed, 2026-12-14: «آره خودکار بفرسته تلگرام اطلاعات
    # پاک بشه بگا میرم»). ON by default so the backup survives the
    # host being wiped/replaced — Telegram keeps the file. Set
    # BACKUP_SEND_TO_TELEGRAM=0 to turn it off. The destination is
    # always OWNER_ID's private chat — deliberately not
    # configurable, so a stray env var can never send the full
    # database dump to a group or another person.
    backup_send_to_telegram: bool = os.getenv(
        "BACKUP_SEND_TO_TELEGRAM", "1").strip().lower() not in ("0", "false", "no", "off", "")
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
    # Allowed groups (Saeed 2026-12-31): ONLY the new group
    # -1005798860911 by default; both previous groups
    # (-1003428114847 and «Meowie Gap» -1003884978618) are silent
    # now. See _allowed_chat_ids above for the env rules (stale
    # old-group env migrates itself, ALLOWED_CHAT_IDS replaces
    # the list, 0 = no lock). The bot silently ignores every
    # other group/chat.
    allowed_chat_ids: tuple = _allowed_chat_ids()
    # First allowed group (0 = no lock); kept for call sites and
    # tests that need a single group id.
    allowed_chat_id: int = allowed_chat_ids[0] if allowed_chat_ids else 0
    # Intermediary account shown in the «بانک» deposit guide.
    # Reference screenshot showed 864932348810; Saeed asked
    # 2026-12-11 to use 445566778899 instead in the clone.
    # The bank itself (card-to-card, interest, recent transactions)
    # lives in the separate Meowie bot (../meowie-bank-bot/) since
    # Saeed decided 2026-12-11: «بانک جدا باشه (Meowie جدا)».
    # Normalised: a Railway env value with spaces/Persian digits
    # made receipt parsing reject the real account (2026-12-14
    # 23:06 Tehran: «شماره حساب واسطه تو این پیام نیست» while the
    # receipt showed 445566778899).
    bank_account_number: str = "".join(
        ch for ch in os.getenv("BANK_ACCOUNT_NUMBER", "445566778899")
        .translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
                                 "01234567890123456789"))
        if ch.isdigit()) or "445566778899"
    # Optional: username (without @) of the Meowie bank bot whose
    # receipts «ثبت تراکنش» may claim. Empty = any bot's receipt
    # (only group admins can add bots, so risk is low); set it to
    # lock claims to the real bank bot only.
    bank_bot_username: str = os.getenv("BANK_BOT_USERNAME", "").lstrip("@")
    # The five real Meowie bank bots (Saeed, 2026-12-15). Forwarded
    # «تراکنش‌های اخیر» panels only credit when forwarded from one
    # of these — a fake panel from any other bot is ignored.
    bank_bot_usernames: frozenset = frozenset(
        u.strip().lstrip("@").lower()
        for u in os.getenv(
            "BANK_BOT_USERNAMES",
            "MeowieQIVBot,MeowieeQBot,MeowieQVBot,MeowieQBot,"
            "MeowieeeQBot").split(",") if u.strip())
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
    # (emoji_diamond removed 2026-12-14: coin replaced diamond everywhere.)
    # Saeed 2026-12-30: every 🔥 in the bot (table header, big-table
    # announcement, game-start line, join button, team 1/2 buttons,
    # profile biggest win) is this premium emoji — the same id as
    # the 🃏 joker beside «کازینو», deliberately.
    emoji_fire: str = os.getenv("EMOJI_FIRE", "5875308385238262342")
    emoji_crown: str = os.getenv("EMOJI_CROWN", "5837050654811496370")
    # Saeid 2026-12-24 sent this premium sticker for the money
    # (پول) spots only — «فقط پول‌ها» (💰/💸/💲, replaces
    # 5990020519263477551). Coin 🪙 keeps emoji_coin and the
    # balance (موجودی) spots keep emoji_balance below.
    emoji_money: str = os.getenv("EMOJI_MONEY", "5823592920250327036")
    # Saeed 2026-12-24: this premium sticker ONLY for the balance
    # (موجودی) spots — «فقط موجودی‌ها»; deposit/charge and every
    # other money/coin spot keeps emoji_money / emoji_coin.
    emoji_balance: str = os.getenv(
        "EMOJI_BALANCE", "5823445637231814311")
    # Saeed 2026-12-30: every ⚔️ in the bot is this premium emoji
    # (replaces 5960625586995994541).
    emoji_swords: str = os.getenv("EMOJI_SWORDS", "5909260380886014884")
    # Coin 🪙 everywhere (buttons + texts, replacing the diamond).
    # Saeed 2026-12-14: «گفتم سکه میویی رو بزار» — the MeowieQ coin
    # he sent, custom_emoji_id 5825623013852192219. (The earlier
    # 2026-12-12 coin for the شیر یا خط button is replaced.)
    emoji_coin: str = os.getenv("EMOJI_COIN", "5825623013852192219")
    # Saeed 2026-12-18 msg 2146 sent this exact premium 🪙 for the
    # «شیر یا خط» menu button only («دکمه شیر یا خط هم بشه این»);
    # every other coin spot keeps emoji_coin above.
    emoji_coin_flip: str = os.getenv(
        "EMOJI_COIN_FLIP", "6012360486710943087")
    # Saeed 2026-12-18 msgs 2168/2197 sent this exact premium
    # 🤘 for beside «میویی» in the entry-panel title only
    # («بغل میویی گفتم استیکر 🤘 باشه»); the rules-panel 🤘
    # keeps emoji_rule_bullet1 below.
    emoji_entry_rock: str = os.getenv(
        "EMOJI_ENTRY_ROCK", "6037594033755268168")
    # Saeed 2026-12-18 msg 2174 sent this exact premium 🃏 for
    # the entry panel title; msg 2186 put it beside «کازینو»
    # and msg 2197 put the premium 🤘 beside «میویی». The
    # 🎮 on the «همه بازی‌های کازینو» line keeps emoji_game.
    emoji_entry_joker: str = os.getenv(
        "EMOJI_ENTRY_JOKER", "5875308385238262342")
    # Added 2026-12-14 at Saeed's request («یه سری علامتا هنوز پریم
    # نیست»): the rest of the UI symbols, taken from the packs he
    # already sent (MeowieQ / MeowieeeQ in emoji_ids_casino.json).
    # Diamond is no longer used in texts/buttons — coin replaces it
    # everywhere (Saeed 2026-12-14: «به جای الماس سکه بزار»).
    emoji_check: str = os.getenv("EMOJI_CHECK", "5830144944399981619")
    emoji_cross: str = os.getenv("EMOJI_CROSS", "5857415006022278161")
    emoji_trophy: str = os.getenv("EMOJI_TROPHY", "5873162413418750112")
    emoji_leaderboard_my_rank: str = os.getenv(
        "EMOJI_LEADERBOARD_MY_RANK", "5865979621782068890")
    emoji_leaderboard_paw: str = os.getenv(
        "EMOJI_LEADERBOARD_PAW", "5084923566848213749")
    # Saeed 2026-12-22 asked for the previous premium 🏦 beside
    # «بانک» back (reverts the same-day 5832240029446971049 pick).
    emoji_bank: str = os.getenv("EMOJI_BANK", "5859667780793539624")
    emoji_user: str = os.getenv("EMOJI_USER", "5843973755545590553")
    emoji_medal1: str = os.getenv("EMOJI_MEDAL1", "5832692422647226240")
    emoji_medal2: str = os.getenv("EMOJI_MEDAL2", "5834620746999012948")
    emoji_medal3: str = os.getenv("EMOJI_MEDAL3", "5832346686369832003")
    emoji_hourglass: str = os.getenv("EMOJI_HOURGLASS", "5818984798298841943")
    emoji_alarm: str = os.getenv("EMOJI_ALARM", "5906896396526560494")
    emoji_search: str = os.getenv("EMOJI_SEARCH", "5823239319887815835")
    emoji_trash: str = os.getenv("EMOJI_TRASH", "5807827839063432240")
    emoji_down: str = os.getenv("EMOJI_DOWN", "5872846501394260078")
    emoji_plus: str = os.getenv("EMOJI_PLUS", "5819032824623144971")
    emoji_card: str = os.getenv("EMOJI_CARD", "5888625992196431593")
    emoji_receipt: str = os.getenv("EMOJI_RECEIPT", "5888937012253171131")
    emoji_megaphone: str = os.getenv("EMOJI_MEGAPHONE", "5883982896326254229")
    emoji_gear: str = os.getenv("EMOJI_GEAR", "5901989641204018165")
    emoji_no_entry: str = os.getenv("EMOJI_NO_ENTRY", "5873075766748520540")
    emoji_gift: str = os.getenv("EMOJI_GIFT", "5929398662198206659")
    emoji_robot: str = os.getenv("EMOJI_ROBOT", "5911319564301376749")
    emoji_briefcase: str = os.getenv("EMOJI_BRIEFCASE", "5908979477139955285")
    emoji_scales: str = os.getenv("EMOJI_SCALES", "5893156693067440893")
    emoji_globe: str = os.getenv("EMOJI_GLOBE", "5805148385061118434")
    emoji_users: str = os.getenv("EMOJI_USERS", "5816404884458577332")
    emoji_refresh: str = os.getenv("EMOJI_REFRESH", "5816711927375602899")
    emoji_pencil: str = os.getenv("EMOJI_PENCIL", "5857356362538820034")
    emoji_outbox: str = os.getenv("EMOJI_OUTBOX", "5888594273862950655")
    emoji_inbox: str = os.getenv("EMOJI_INBOX", "5889002570633977838")
    emoji_question: str = os.getenv("EMOJI_QUESTION", "5829923384217050622")
    # Saeed sent the exact 🔙 premium emoji he wants for the back
    # button (2026-12-14 evening, custom_emoji_id below).
    emoji_back: str = os.getenv("EMOJI_BACK", "5832364184066614283")
    # Added 2026-12-14 evening (Saeed, screenshot of the bank panel:
    # «این ایموجی هایی که پرمیوم نیستن چرا درست نمیکنی؟»): every
    # remaining UI emoji that exists in the packs he already sent.
    # MeowieQ/MeowieeeQ variants preferred (same style as the rest);
    # single-option packs used where that is all there is.
    # (The then-plain 📁 🧹 🆔 ⏱️ 🏁 🗄️ 💾 were replaced
    # 2026-12-14 evening — see emoji_ticket/folder/id_card below.)
    emoji_dice: str = os.getenv("EMOJI_DICE", "5875483791702630534")
    emoji_bowling: str = os.getenv("EMOJI_BOWLING", "5929469353064931405")
    emoji_basketball: str = os.getenv("EMOJI_BASKETBALL", "5929547568714359397")
    emoji_dart: str = os.getenv("EMOJI_DART", "5832335747088130009")
    # Saeed 2026-12-30: ⚽ penalty game premium emoji (menu button
    # and every ⚽ in texts).
    emoji_football: str = os.getenv(
        "EMOJI_FOOTBALL", "5909035835700813951")
    # Same premium ⚽ under the game key, for the playing-table
    # «کپی ایموجی» button (emoji=game for every game).
    emoji_penalty: str = os.getenv(
        "EMOJI_PENALTY", "5909035835700813951")
    emoji_warning: str = os.getenv("EMOJI_WARNING", "5767342218905919987")
    # Saeed 2026-12-30: every 💀 in the bot (result-panel loser line,
    # profile «باخت») is this premium emoji.
    emoji_skull: str = os.getenv("EMOJI_SKULL", "5872823922751185495")
    emoji_cat_grin: str = os.getenv("EMOJI_CAT_GRIN", "5429316593219811901")
    emoji_bolt: str = os.getenv("EMOJI_BOLT", "5411590687663608498")
    emoji_game: str = os.getenv("EMOJI_GAME", "5361741454685256344")
    emoji_cat: str = os.getenv("EMOJI_CAT", "5818862056723455339")
    # Saeed 2026-12-22: standing Meowie-pack cat for the last
    # rules line only («بازی کنین و لذت ببرین»); every other
    # 🐱 keeps emoji_cat above. Scoped in premium.py.
    emoji_cat_standing: str = os.getenv(
        "EMOJI_CAT_STANDING", "6037086549009506161")
    emoji_exclaim: str = os.getenv("EMOJI_EXCLAIM", "5818716826699307883")
    emoji_double_exclaim: str = os.getenv("EMOJI_DOUBLE_EXCLAIM", "5440660757194744323")
    emoji_paperclip: str = os.getenv("EMOJI_PAPERCLIP", "5305265301917549162")
    emoji_package: str = os.getenv("EMOJI_PACKAGE", "5830338333892418460")
    emoji_keycap1: str = os.getenv("EMOJI_KEYCAP1", "5845974321247297274")
    emoji_keycap2: str = os.getenv("EMOJI_KEYCAP2", "5843861725618642819")
    emoji_keycap3: str = os.getenv("EMOJI_KEYCAP3", "5843973811380167207")
    emoji_keycap4: str = os.getenv("EMOJI_KEYCAP4", "5846158858812136854")
    emoji_keycap5: str = os.getenv("EMOJI_KEYCAP5", "5846159120805141727")
    emoji_keycap6: str = os.getenv("EMOJI_KEYCAP6", "5845716047683921674")
    # Saeed 2026-12-17: change-account guide's bottom command list
    # («ثبت حساب»/«ثبت حساب میویی»/«ثبت کارت میویی») renumbered
    # 4/5/6 -> 1/2/3 with the MeowieeeQ keycap sticker he sent
    # (1️⃣ = 5823595033374237990; 2️⃣/3️⃣ are the same set's).
    # Scoped to those three lines in premium.py — every other
    # keycap keeps the MeowieQ ids above.
    emoji_guide_keycap1: str = os.getenv("EMOJI_GUIDE_KEYCAP1", "5823595033374237990")
    emoji_guide_keycap2: str = os.getenv("EMOJI_GUIDE_KEYCAP2", "5825609592079393366")
    emoji_guide_keycap3: str = os.getenv("EMOJI_GUIDE_KEYCAP3", "5825458508014821771")
    # Copy-button icon (📋 itself is in no pack; 📝 from MeowieQ).
    emoji_copy: str = os.getenv("EMOJI_COPY", "5859215993183674044")
    # Saeed 2026-12-14 ~19:35 re-sent MeowieQ/MeowieeeQ («مثلا دکمه
    # برگشت تو دکمه شیشه ای معمولیه ولی تو این پک یه دونه پریمیوم
    # هست»): the «بازگشت» glass button had NO emoji in its label, so
    # no premium icon was inferred for it (see
    # premium.concept_for_button). The same packs also hold the
    # substitutes for the last plain symbols: 🎟 ticket (MeowieQ),
    # 🗂 folder (MeowieeeQ, replaces 📁/🗄) and 🪪 id card
    # (MeowieQ, replaces 🆔). 🧹/💾/⏱️/🏁 have no pack entry, so
    # their UI spots now use 🗑️/📦/⏳/🏆, which are already wired.
    # Saeed 2026-12-14 ~19:40 sent his picks: 💳 card
    # 5888625992196431593, 🎰 wheel 5875360259853263196 and
    # 🎟 ticket 5902293707708701317 were already exactly those;
    # 🏦 bank -> 5886285995229323603 and 🏆 trophy ->
    # 5873162413418750112 replaced the earlier pack choices.
    emoji_ticket: str = os.getenv("EMOJI_TICKET", "5902293707708701317")
    emoji_folder: str = os.getenv("EMOJI_FOLDER", "5765170391383286478")
    emoji_id_card: str = os.getenv("EMOJI_ID_CARD", "5843911663203392756")
    # Saeed 2026-12-15 ~14:56 Tehran sent these exact premium
    # emojis in a copy of the remaining-plain list («استیکر هایی که
    # تو متن گزاشتم پریمیوم هستن همینا اوکی بشن»): wave, pray,
    # lock, envelope, chart and prohibition are new; his check
    # (5830144944399981619) and cat (5818862056723455339) already
    # matched emoji_check/emoji_cat above, and his cross
    # 5857415006022278161 replaced the earlier emoji_cross pick.
    # He sent two different pray variants (5382319231410904354 in
    # the welcome quote, 5981152945100562822 in the list); the
    # list one is wired here.
    emoji_wave: str = os.getenv("EMOJI_WAVE", "5359595813578224654")
    emoji_pray: str = os.getenv("EMOJI_PRAY", "5981152945100562822")
    # Saeed 2026-12-17 msg 2032 sent this exact premium 🗝 as the
    # lock sticker (replaces 5818736497649524154).
    emoji_lock: str = os.getenv("EMOJI_LOCK", "6012628067468451853")
    emoji_envelope: str = os.getenv("EMOJI_ENVELOPE", "5253742260054409879")
    emoji_chart: str = os.getenv("EMOJI_CHART", "6044084382174552276")
    emoji_prohibition: str = os.getenv("EMOJI_PROHIBITION", "5309915312685070670")
    # Saeed 2026-12-15 evening sent the exact premium picks for
    # the last plain symbols: ✍️ rules (replaces 📜), ▶️ bullet
    # (replaces ▸), ⬅️ guide arrow (replaces ←; back buttons keep
    # his 🔙), and a new 👑 crown pick. His 🔙/⛔️/❌ already
    # matched emoji_back/emoji_no_entry/emoji_cross above; refund
    # labels now use 🔙 instead of ↩️.
    emoji_rules: str = os.getenv("EMOJI_RULES", "5911198059676574025")
    emoji_bullet: str = os.getenv("EMOJI_BULLET", "5893483071927230428")
    emoji_arrow: str = os.getenv("EMOJI_ARROW", "5845874566336880660")
    # He sent the matching ➡️ in the same message (2026-12-15).
    emoji_arrow_right: str = os.getenv(
        "EMOJI_ARROW_RIGHT", "5843732253829503840")
    # Saeed then sent the matching ➡️ pick too (same evening).
    emoji_arrow_right: str = os.getenv("EMOJI_ARROW_RIGHT", "5843732253829503840")
    # Saeed 2026-12-15 ~20:47 Tehran sent the premium picks for
    # the last plain slot-result symbols: 🍇 grape and 🍋 lemon
    # («برای لیمو و انگور»).
    emoji_grape: str = os.getenv("EMOJI_GRAPE", "5346099823743346885")
    emoji_lemon: str = os.getenv("EMOJI_LEMON", "5219705713680463026")
    # Saeed then sent premium 7️⃣ for the wheel score symbols.
    emoji_seven: str = os.getenv("EMOJI_SEVEN", "5884468176091094657")
    # Saeed then sent premium B/A/R letters for the BAR slot symbol
    # (fallbacks 🅱️🅰️🩸 in his message). premium.py attaches them
    # to the emoji fallbacks wheel.BAR_DISPLAY renders reversed (®️🅰️🅱️) —
    # attaching to Latin B/A/R never rendered (2026-12-22).
    emoji_bar_b: str = os.getenv("EMOJI_BAR_B", "5294446571356697709")
    emoji_bar_a: str = os.getenv("EMOJI_BAR_A", "5293991227513914037")
    emoji_bar_r: str = os.getenv("EMOJI_BAR_R", "5328162635860948105")
    # Saeed 2026-12-15 ~21:06 Tehran sent premium ➖➖➖ «این برای
    # خط» — replaces the old divider line in every panel.
    emoji_line: str = os.getenv("EMOJI_LINE", "5301240299085906131")
    # Saeed 2026-12-15 ~21:10 Tehran then sent premium 🔹 for the
    # plain • list bullets in the panels.
    emoji_dot: str = os.getenv("EMOJI_DOT", "5287664371319722275")
    # Saeed 2026-12-17 sent exact premium picks: duel and team.
    emoji_duel: str = os.getenv("EMOJI_DUEL", "5909260380886014884")
    emoji_team: str = os.getenv("EMOJI_TEAM", "5904279000506704761")
    # Saeed 2026-12-17 msgs 2020/2025 sent these exact premium
    # stickers for the rules bullets («همه یه شکل و زشت هستن» /
    # «از این استیکر ها استفاده کن»): rock hand, four symbol
    # stickers (all with 🔡 fallback in his messages, so each gets
    # a distinct fallback char in premium.py), and his crown.
    emoji_rule_bullet1: str = os.getenv(
        "EMOJI_RULE_BULLET1", "6037086549009506161")
    emoji_rule_bullet2: str = os.getenv(
        "EMOJI_RULE_BULLET2", "5823294866699853697")
    emoji_rule_bullet3: str = os.getenv(
        "EMOJI_RULE_BULLET3", "5821325761633591394")
    emoji_rule_bullet4: str = os.getenv(
        "EMOJI_RULE_BULLET4", "5823424033546313566")
    emoji_rule_bullet5: str = os.getenv(
        "EMOJI_RULE_BULLET5", "5821287283021587934")
    emoji_rule_bullet6: str = os.getenv(
        "EMOJI_RULE_BULLET6", "6039597777732773463")


def premium_emoji_id(name: str) -> str | None:
    """Custom emoji id for a concept, or None when not configured.

    ``name`` is one of the EMOJI_* keys above (wheel, fire, crown, money, swords, coin, check, ...). Never invent an id — an empty setting
    means the plain unicode emoji stays.
    """
    value = getattr(settings, f"emoji_{name}", "") or ""
    return value.strip() or None


settings = Settings()


def fmt(n: int) -> str:
    """Format a balance the way the reference bot does: 1,046,000,000."""
    return f"{n:,}"
