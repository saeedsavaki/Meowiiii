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
    ("⬅️", "back"),
    ("🎰", "wheel"),
    ("🔥", "fire"),
    ("👑", "crown"),
    ("💰", "money"),
    ("💸", "money"),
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
    ("⬅", "back"),
)


def _utf16_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def premium_entities(text: str) -> list[MessageEntity]:
    """Custom-emoji entities for ``text`` (``[]`` when none apply)."""
    entities: list[MessageEntity] = []
    i = 0
    # UTF-16 offset of each Python index, built once per call.
    utf16_offsets = [0] * (len(text) + 1)
    for idx, ch in enumerate(text):
        utf16_offsets[idx + 1] = utf16_offsets[idx] + _utf16_len(ch)
    while i < len(text):
        for emoji, concept in _MAP:
            if text.startswith(emoji, i):
                emoji_id = premium_emoji_id(concept)
                if emoji_id is not None:
                    offset = utf16_offsets[i]
                    length = _utf16_len(emoji)
                    # Validate: the slice must be exactly this emoji.
                    decoded = text[i:i + len(emoji)]
                    if decoded == emoji:
                        entities.append(
                            MessageEntity(
                                type="custom_emoji",
                                offset=offset,
                                length=length,
                                custom_emoji_id=emoji_id,
                            )
                        )
                i += len(emoji)
                break
        else:
            i += 1
    return entities
