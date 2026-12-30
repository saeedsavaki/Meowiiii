"""Premium (custom) emoji in message texts — Bot API 9.4.

A bot may use custom emoji in messages it sends directly to private /
group / supergroup chats IF its owner has Telegram Premium (Saeed
does, and he owns @Savakicasinobot). The mechanism is a
``MessageEntity`` of type ``custom_emoji`` attached to the fallback
unicode emoji already in the text: clients that support custom emoji
show the premium one, older clients show the fallback character.
Nothing in the text itself changes — only ``entities`` are added.

``premium_entities(text)`` scans a message text for the emoji mapped
in ``_MAP`` and returns the entities for the ones whose
``custom_emoji_id`` is configured in ``config.py``. When nothing is
configured it returns ``[]`` and the send behaves exactly as before.

Offsets and lengths are in UTF-16 code units, as Telegram requires
(Python strings are code points — an astral emoji is 2 UTF-16 units,
``⚔️`` is ``⚔`` + variation selector = 2 units). Every entity is
validated against the text before it is returned, so a bad mapping
can never produce an offset Telegram rejects.
"""
from __future__ import annotations

import re

from telegram import MessageEntity

from .config import premium_emoji_id

# Unicode emoji in our texts -> premium concept in config.py.
# Longer forms first: "⚔️" must match before bare "⚔".
_MAP: tuple[tuple[str, str], ...] = (
    # Longer (variation-selector) forms first.
    ("⚔️", "swords"),
    ("🗑️", "trash"),
    ("⚙️", "gear"),
    ("⛔️", "no_entry"),
    ("⚖️", "scales"),
    ("✏️", "pencil"),
    ("✉️", "envelope"),
    ("⬅️", "arrow"),
    ("➡️", "arrow_right"),
    ("⚠️", "warning"),
    ("‼️", "double_exclaim"),
    ("❗️", "exclaim"),
    ("1️⃣", "keycap1"),
    ("2️⃣", "keycap2"),
    ("3️⃣", "keycap3"),
    ("4️⃣", "keycap4"),
    ("5️⃣", "keycap5"),
    ("6️⃣", "keycap6"),
    ("🎰", "wheel"),
    ("🔥", "fire"),
    ("👑", "crown"),
    ("💰", "money"),
    ("💸", "money"),
    ("💲", "money"),
    # Coin replaces diamond everywhere (Saeed 2026-12-14).
    ("🪙", "coin"),
    ("✅", "check"),
    ("❌", "cross"),
    ("🏆", "trophy"),
    ("🏦", "bank"),
    ("👤", "user"),
    ("🥇", "medal1"),
    ("🥈", "medal2"),
    ("🥉", "medal3"),
    ("⏳", "hourglass"),
    ("⏰", "alarm"),
    ("🔍", "search"),
    ("🗑", "trash"),
    ("👇", "down"),
    ("➕", "plus"),
    ("💳", "card"),
    ("🧾", "receipt"),
    ("📣", "megaphone"),
    ("⚙", "gear"),
    ("⛔", "no_entry"),
    ("🎁", "gift"),
    ("🤖", "robot"),
    ("💼", "briefcase"),
    ("⚖", "scales"),
    ("🌐", "globe"),
    ("👥", "users"),
    ("🔄", "refresh"),
    ("✏", "pencil"),
    ("📤", "outbox"),
    ("📥", "inbox"),
    ("❓", "question"),
    ("⬅", "arrow"),
    ("➡", "arrow_right"),
    # Added 2026-12-14 evening with the config ids (Saeed: the
    # non-premium emojis in the bank-panel screenshot).
    ("🎲", "dice"),
    ("🎳", "bowling"),
    ("🏀", "basketball"),
    ("🎯", "dart"),
    ("⚽", "football"),
    ("💀", "skull"),
    ("😸", "cat_grin"),
    ("⚡", "bolt"),
    ("🎮", "game"),
    # Saeed 2026-12-18 msg 2174: premium 🃏 he sent for the
    # entry-panel title beside «کازینو» (entry_joker in config;
    # msg 2186 swapped it there, cat now beside «میویی»).
    ("🃏", "entry_joker"),
    ("🐱", "cat"),
    ("📎", "paperclip"),
    ("📦", "package"),
    ("📝", "copy"),
    ("⚠", "warning"),
    ("‼", "double_exclaim"),
    ("❗", "exclaim"),
    # Saeed 2026-12-14 ~19:35 (MeowieQ/MeowieeeQ re-sent): ticket,
    # folder and id-card substitutes for the last plain symbols,
    # plus 🔙 as a back-arrow form.
    ("🎟️", "ticket"),
    ("🗂️", "folder"),
    ("🎟", "ticket"),
    ("🗂", "folder"),
    ("🪪", "id_card"),
    ("🔙", "back"),
    # Saeed 2026-12-15: exact premium picks he sent for the last
    # plain list (welcome wave/pray, private-table lock, deposit
    # envelope, daily-report chart, anti-spam prohibition).
    ("👋", "wave"),
    ("🙏", "pray"),
    ("🔒", "lock"),
    ("🗝", "lock"),
    ("📨", "envelope"),
    ("✉", "envelope"),
    ("📊", "chart"),
    ("🚫", "prohibition"),
    # Saeed 2026-12-15 evening: last plain symbols wired with his
    # exact picks (✍️ rules, ▶️ bullet; ⬅️ guide arrow above).
    ("✍️", "rules"),
    ("▶️", "bullet"),
    ("✍", "rules"),
    ("▶", "bullet"),
    ("➡️", "arrow_right"),
    ("➡", "arrow_right"),
    # Saeed 2026-12-15 ~20:47: premium grape/lemon for the
    # slot-result symbols (the last plain ones).
    ("🍇", "grape"),
    ("🍋", "lemon"),
    ("7️⃣", "seven"),
    # Saeed 2026-12-15 ~21:06: premium ➖ for the divider line
    # (was a box-drawing line, not an emoji).
    ("➖", "line"),
    # Saeed 2026-12-15 ~21:10: premium 🔹 for the list bullets
    # (was a plain •, not an emoji).
    ("🔹", "dot"),
    # Saeed 2026-12-17: duel / team premium picks.
    ("🆚", "duel"),
    ("🤝", "team"),
    # Saeed 2026-12-17: his six rules-bullet stickers, rotating so
    # they are not all the same shape. Four share the 🔡 fallback
    # in his messages; distinct fallback chars here (🔡/🔠/🔢/🔣,
    # 🫅 for his crown) let each carry its own custom_emoji_id.
    ("✨", "leaderboard_my_rank"),
    ("🐾", "leaderboard_paw"),
    ("🤘", "rule_bullet1"),
    ("🔡", "rule_bullet2"),
    ("🔠", "rule_bullet3"),
    ("🔢", "rule_bullet4"),
    ("🔣", "rule_bullet5"),
    ("🫅", "rule_bullet6"),
)


def concept_for_text(text: str) -> str | None:
    """First premium concept whose emoji appears in ``text``.

    Used for button icons: a button labelled «🏆 برترین‌ها» gets the
    trophy premium icon even when the call site did not pass
    ``emoji=`` explicitly (Saeed 2026-12-14: buttons whose emoji
    stayed plain). Returns None when no mapped emoji is present or
    its id is not configured.
    """
    best: tuple[int, str] | None = None
    for emoji, concept in _MAP:
        idx = text.find(emoji)
        if idx >= 0 and (best is None or idx < best[0]):
            if premium_emoji_id(concept) is not None:
                best = (idx, concept)
    return best[1] if best else None


def concept_for_button(text: str, callback_data: str = "") -> str | None:
    """Premium icon concept for one glass button.

    First the label emoji (concept_for_text). Buttons whose label
    carries NO emoji at all — «بازگشت», «تیکت پشتیبانی», «مسدودها»
    — stayed plain even though Saeed's MeowieQ/MeowieeeQ packs hold
    premium back/ticket/no-entry icons (his 2026-12-14 ~19:35
    example was exactly the back button), so those are inferred
    from the label/callback instead. The label text itself is left
    untouched: the premium icon renders before it.
    """
    label = text or ""
    cb = callback_data or ""
    # Back buttons keep Saeed's 🔙 even though their label starts
    # with ⬅️ (which now maps to the guide-arrow premium in texts).
    if (cb.endswith(":back") or cb.endswith("_back")
            or "بازگشت" in label or "برگرد" in label):
        return "back"
    concept = concept_for_text(text or "")
    if concept:
        return concept
    if "تیکت" in label or cb.endswith(":ticket") or cb.endswith(":tickets"):
        return "ticket"
    if cb == "admin:bans" or "مسدودها" in label:
        return "no_entry"
    if cb == "admin:cleanlogs":
        return "trash"
    return None


def strip_leading_premium_emoji(text: str) -> str:
    """Drop the plain unicode emoji at the start of a button label.

    Saeed 2026-12-14 ~19:45 (screenshot): «اینا رو نگاه کن هنوز
    معمولین» — every glass button showed TWO emojis: the premium
    icon (icon_custom_emoji_id, rendered before the label) AND the
    plain unicode emoji still inside the label text. When a premium
    icon is attached, the label must carry no emoji of its own, so
    the leading mapped emoji (+ following space) is removed. Labels
    with no leading mapped emoji are returned unchanged.
    """
    for emoji, _concept in _MAP:
        if text.startswith(emoji):
            return text[len(emoji):].lstrip()
    return text


def _utf16_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def mention_entities(text: str, mentions=None) -> list[MessageEntity]:
    """Clickable-profile ``text_mention`` entities (Saeed 2026-12-17:
    «هرجا اسم کاربر یا بازیکن میاد بزنی روش بری تو پروفایلش»).

    ``mentions`` is [(display_name, telegram_id), ...] in the order
    the names appear in ``text``; when omitted it is read from
    ``text.mentions`` (services.MentionText). Each name is located
    sequentially (cursor advances past the previous hit) so a name
    repeated later — winner/loser lines after the player list —
    gets its own entity. A name that is not found is skipped, never
    guessed at an offset Telegram would reject.
    """
    if mentions is None:
        mentions = getattr(text, "mentions", ()) or ()
    if not mentions:
        return []
    from telegram import User
    entities: list[MessageEntity] = []
    cursor = 0
    for name, uid in mentions:
        name = str(name)
        if not name or not uid:
            continue
        idx = text.find(name, cursor)
        if idx < 0:
            continue
        entities.append(MessageEntity(
            type="text_mention",
            offset=_utf16_len(text[:idx]),
            length=_utf16_len(name),
            user=User(id=int(uid), first_name=name[:64], is_bot=False),
        ))
        cursor = idx + len(name)
    return entities


def code_entities(text: str, needles: tuple[str, ...]) -> list[MessageEntity]:
    """Tap-to-copy ``code`` entities for each needle found in ``text``.

    Saeed 2026-12-14 forwarded the Meowie bank panel whose examples
    are code-formatted so one tap copies them; the intermediary
    account number in our deposit panel gets the same treatment.
    """
    entities: list[MessageEntity] = []
    for needle in needles:
        if not needle:
            continue
        start = 0
        while True:
            idx = text.find(needle, start)
            if idx < 0:
                break
            entities.append(MessageEntity(
                type="code",
                offset=_utf16_len(text[:idx]),
                length=_utf16_len(needle),
            ))
            start = idx + len(needle)
    return entities


# Telegram renders at most 50 custom-emoji entities in one
# message; any beyond that silently render as the plain fallback
# emoji (Saeed 2026-12-17 profile screenshot: 67 entities, so the
# tail of the last divider and every per-game sticker was plain).
MAX_CUSTOM_EMOJI_ENTITIES = 50

# Slot-result symbols (🍇 🍋 7️⃣ BAR): the score itself, so they
# outrank every decorative sticker when the 50-entity cap bites.
SLOT_CONCEPTS = frozenset(
    {"grape", "lemon", "seven", "bar_b", "bar_a", "bar_r"})

# Emoji fallbacks for the BAR letters in LOGICAL (reversed)
# order: wheel.BAR_DISPLAY renders ®️🅰️🅱️ so the RTL Persian
# panel flips it back to a visual B-A-R (an LTR isolate had no
# effect on Saeed's Android Telegram, live test 2026-12-22
# 01:29). Each letter keeps its own premium id; keep in sync
# with wheel.BAR_DISPLAY.
_BAR_PARTS: tuple[tuple[str, str], ...] = (
    ("®️", "bar_r"), ("🅰️", "bar_a"), ("🅱️", "bar_b"))
_BAR_FALLBACK = "".join(fb for fb, _c in _BAR_PARTS)

# Saeed 2026-12-17: the change-account guide's bottom command list
# is numbered 1/2/3 with the MeowieeeQ keycap sticker he sent,
# while the guide's own steps above it (and every other panel)
# keep the MeowieQ keycaps. The three command lines are the only
# places these exact emoji+text pairs occur, so they key the
# override; the fallback text stays plain 1️⃣/2️⃣/3️⃣.
_GUIDE_KEYCAPS: tuple[tuple[str, str, str], ...] = (
    ("1️⃣", " ثبت حساب\n", "guide_keycap1"),
    ("2️⃣", " ثبت حساب میویی\n", "guide_keycap2"),
    ("3️⃣", " ثبت کارت میویی\n", "guide_keycap3"),
)

# Saeed 2026-12-18 msgs 2168/2197: the 🤘 beside «میویی» in
# the entry-panel title (🃏 کازینو میویی 🤘) is the exact
# premium sticker he sent (6037594033755268168); every other
# 🤘 (rules bullets, profile) keeps rule_bullet1. The title
# is the only 🤘 immediately followed by a newline, so that
# suffix scopes the override (same mechanism as _GUIDE_KEYCAPS).
_ENTRY_ROCK: tuple[tuple[str, str, str], ...] = (
    ("🤘", "\n", "entry_rock"),
    # Saeed 2026-12-18 msg 2202: entry-panel square of the six
    # game stickers instead of 🎮; its شیر یا خط coin is the
    # coin_flip sticker he picked for that button (msg 2146),
    # scoped by the square's closing corner.
    ("🪙", " ┘\n", "coin_flip"),
)

# Saeed 2026-12-22: standing Meowie-pack cat before the last
# rules line («بازی کنین و لذت ببرین»). 🐱 everywhere else
# keeps the generic cat mapping in _MAP; the exact suffix
# scopes this override to that one line.
_RULES_CAT_STANDING: tuple[tuple[str, str, str], ...] = (
    ("🐱", " بازی کنین و لذت ببرین", "cat_standing"),
)

# «موجودی حسابت: 💰 …» / «موجودی جدیدت: 💰 …» — the balance
# emoji after the label (the before-label form is «💰 موجودی…»).
_BALANCE_PREFIX = re.compile(r"موجودی[^\n:]*:\s*$")


def premium_entities(text: str) -> list[MessageEntity]:
    """Custom-emoji entities for ``text`` (``[]`` when none apply).

    Capped at Telegram's 50-entity limit: meaningful stickers get
    priority and the decorative ➖ divider segments fill whatever
    budget is left, so a long panel never loses its tail stickers
    to divider characters.
    """
    tagged: list[tuple[str, MessageEntity]] = []
    i = 0
    # UTF-16 offset of each Python index, built once per call.
    utf16_offsets = [0] * (len(text) + 1)
    for idx, ch in enumerate(text):
        utf16_offsets[idx + 1] = utf16_offsets[idx] + _utf16_len(ch)
    while i < len(text):
        # BAR slot symbol: Saeed's premium B/A/R letters attach to
        # the EMOJI fallbacks wheel.BAR_DISPLAY renders in
        # reversed logical order (®️🅰️🅱️, visual B-A-R in RTL),
        # never to Latin letters — a custom_emoji entity must sit
        # on an emoji; on plain B/A/R Telegram dropped it and BAR
        # stayed plain while every other sticker was premium
        # (Saeed 2026-12-22 01:14 screenshot). The exact sequence
        # is matched, so names/words containing BAR or a stray ®
        # are untouched.
        if text.startswith(_BAR_FALLBACK, i):
            pos = i
            for fallback, concept in _BAR_PARTS:
                emoji_id = premium_emoji_id(concept)
                if emoji_id is not None:
                    tagged.append((concept, MessageEntity(
                        type="custom_emoji",
                        offset=utf16_offsets[pos],
                        length=_utf16_len(fallback),
                        custom_emoji_id=emoji_id,
                    )))
                pos += len(fallback)
            i = pos
            continue
        # Scoped overrides instead of the generic mapping:
        # change-account guide MeowieeeQ keycaps (_GUIDE_KEYCAPS)
        # the entry-panel 🤘 beside «میویی» (_ENTRY_ROCK), and
        # the standing cat on the last rules line.
        guide_hit = False
        for emoji, suffix, concept in (_GUIDE_KEYCAPS + _ENTRY_ROCK
                                       + _RULES_CAT_STANDING):
            if text.startswith(emoji + suffix, i):
                emoji_id = premium_emoji_id(concept)
                if emoji_id is not None:
                    tagged.append((concept, MessageEntity(
                        type="custom_emoji",
                        offset=utf16_offsets[i],
                        length=_utf16_len(emoji),
                        custom_emoji_id=emoji_id,
                    )))
                i += len(emoji)
                guide_hit = True
                break
        if guide_hit:
            continue
        # Saeed 2026-12-24: balance (موجودی) spots only get his
        # balance sticker («فقط موجودی‌ها») — 💰/🪙 right before
        # «موجودی…» or right after «موجودی …:». Deposit, charge
        # and every other money/coin spot keeps the generic map.
        if text[i] in "💰🪙" and (
                text.startswith(" موجودی", i + 1)
                or _BALANCE_PREFIX.search(text[:i])):
            emoji_id = premium_emoji_id("balance")
            if emoji_id is not None:
                tagged.append(("balance", MessageEntity(
                    type="custom_emoji",
                    offset=utf16_offsets[i],
                    length=_utf16_len(text[i]),
                    custom_emoji_id=emoji_id,
                )))
            i += 1
            continue
        for emoji, concept in _MAP:
            if text.startswith(emoji, i):
                emoji_id = premium_emoji_id(concept)
                if emoji_id is not None:
                    offset = utf16_offsets[i]
                    length = _utf16_len(emoji)
                    # Validate: the slice must be exactly this emoji.
                    decoded = text[i:i + len(emoji)]
                    if decoded == emoji:
                        tagged.append((concept, MessageEntity(
                            type="custom_emoji",
                            offset=offset,
                            length=length,
                            custom_emoji_id=emoji_id,
                        )))
                i += len(emoji)
                break
        else:
            i += 1
    if len(tagged) <= MAX_CUSTOM_EMOJI_ENTITIES:
        return [ent for _concept, ent in tagged]
    # Priority under the cap (Saeed 2026-12-22: «استیکر های اسلات
    # پریمیوم بودن ولی ساده شدن»): slot-result symbols sit at the
    # END of a panel, so keeping the first 50 in text order dropped
    # exactly them. Slot symbols first, then other stickers, then
    # the decorative ➖ divider segments fill what is left.
    slot = [ent for concept, ent in tagged if concept in SLOT_CONCEPTS]
    stickers = [ent for concept, ent in tagged
                if concept not in SLOT_CONCEPTS and concept != "line"]
    lines = [ent for concept, ent in tagged if concept == "line"]
    kept: list[MessageEntity] = []
    for tier in (slot, stickers, lines):
        kept += tier[:MAX_CUSTOM_EMOJI_ENTITIES - len(kept)]
    return sorted(kept, key=lambda ent: ent.offset)
