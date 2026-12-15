"""چرخ شانس — the REAL mechanic: Telegram 🎰 slot dice, value 1-64 is the score.

There is NO random spin button and NO server-side random spin.
Each player spins by REPLYING to the bot's table message with the
Telegram 🎰 slot-machine emoji. Telegram itself rolls the slot machine
(server-side, unforgeable) and delivers the result in the message's
``dice`` field: ``dice.emoji == '🎰'`` and ``dice.value`` in 1..64.

Decoding (verified against Telegram Desktop source / Bot API docs):
  value-1 is three 2-bit numbers, one per reel:
    chunk 0 (bits 0-1) = left reel, chunk 1 (bits 2-3) = middle,
    chunk 2 (bits 4-5) = right reel.
    0 = BAR, 1 = 🍇 (berries/grapes), 2 = 🍋 (lemon), 3 = 7
  So value 1 = BAR BAR BAR, value 22 = 🍇🍇🍇, value 43 = 🍋🍋🍋,
  value 64 = 7 7 7 (jackpot). All 64 combinations are equally likely.

Score (documented, faithful to the finished-game screenshot):
  score = dice.value itself (1-64). Highest score wins.
  Check against the real finished game (2026-12-11, 10:04-10:05):
    ♡nanaz♡: value 25 -> digits of 24 are (0,2,1) = {BAR,🍋,🍇},
      exactly the symbols in the screenshot, score 25.
    18علیرضا: value 57 -> digits of 56 are (0,2,3) = {BAR,🍋,7},
      exactly the symbols in the screenshot, score 57.
    57 > 25, so 18علیرضا won — matches the screenshot.
  Symbol strength for display / tie-break discussion is 7 > BAR >
  🍋 > 🍇 in the README, but the score itself is the dice value, so
  no extra weighting is applied: Telegram already randomised it.

The empty score line in the table stands for the three REELS of the slot machine,
not three rounds: each player spins exactly ONCE, and the three boxes
are replaced by their three symbols, e.g. «امتیاز: 57 | 🍋 7 BAR».

Payout (also from that screenshot, entry 6,892,335 per player):
  pot = entry x players (2 players: 13,784,670)
  winner gets 90% of the pot: 12,406,203
  commission «حق واسطه» = 10% of the pot: 1,378,467
  The table message shows «جایزه برنده» as the FULL pot; the 90/10
  split is applied only at payout. See config.COMMISSION_PERCENT.
"""
from __future__ import annotations

# One spin per player; the three boxes are the three slot reels.
ROUNDS_PER_PLAYER = 1

SYMBOLS = ["BAR", "🍇", "🍋", "7️⃣"]
# Display strength, highest first (for README / tie discussion only).
SYMBOL_RANK = {"7️⃣": 4, "BAR": 3, "🍋": 2, "🍇": 1}


def decode_slot(value: int) -> tuple[str, str, str]:
    """Decode a Telegram 🎰 dice value (1-64) into (left, middle, right)."""
    if not 1 <= value <= 64:
        raise ValueError(f"slot value out of range: {value}")
    v = value - 1
    return (
        SYMBOLS[v & 0b11],
        SYMBOLS[(v >> 2) & 0b11],
        SYMBOLS[(v >> 4) & 0b11],
    )


def score_for_value(value: int) -> int:
    """Score = the Telegram dice value itself (1-64)."""
    if not 1 <= value <= 64:
        raise ValueError(f"slot value out of range: {value}")
    return value


def spin_result(value: int) -> dict:
    """Full decoded result for one 🎰 reply."""
    symbols = decode_slot(value)
    return {
        "value": value,
        "score": score_for_value(value),
        "symbols": list(symbols),
        "symbols_text": " ".join(symbols),
    }


def boxes(rounds: list) -> str:
    """Empty before a spin; the three symbols after it."""
    if not rounds:
        return ""
    first = rounds[0]
    if isinstance(first, dict):
        return first.get("symbols_text") or " ".join(first.get("symbols", []))
    return ""


def score_line(rounds: list) -> str:
    if not rounds:
        return "امتیاز: ..."
    first = rounds[0]
    if isinstance(first, dict):
        return f"امتیاز: {first['score']} | {first.get('symbols_text', '')}"
    return f"امتیاز: {first}"


def decide_winner(players: list[dict], mode: str) -> list[dict]:
    """Return the winning player row(s). For 2v2, both members of the
    winning team. Ties return all tied players — the caller refunds
    every player's entry on a tie (Saeed, 2026-12-11: no re-spin)."""
    if mode == "2v2":
        team_scores = {}
        for p in players:
            team_scores[p["team"]] = team_scores.get(p["team"], 0) + p["total_score"]
        best = max(team_scores.values())
        winning_teams = {t for t, s in team_scores.items() if s == best}
        if len(winning_teams) == 1:
            team = next(iter(winning_teams))
            return [p for p in players if p["team"] == team]
        return players  # full tie — caller refunds every player's entry
    best = max(p["total_score"] for p in players)
    return [p for p in players if p["total_score"] == best]
