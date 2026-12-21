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
# Display form of the BAR symbol (Saeed 2026-12-22 screenshot:
# every table sticker was premium except plain Latin "BAR").
# A custom_emoji entity must sit on an EMOJI, not a Latin letter:
# Telegram drops/rejects entities on plain B/A/R, so the premium
# letters never rendered. The panel therefore shows emoji
# fallbacks and premium.py attaches bar_b/bar_a/bar_r to them.
# Stored symbols_text and game logic keep the literal "BAR".
#
# The fallbacks are written in REVERSED logical order
# (®️🅰️🅱️) on purpose — see display_symbols_text below.
BAR_DISPLAY = "®️🅰️🅱️"


def display_symbols_text(symbols_text: str) -> str:
    """Panel display of stored symbols_text, token-wise (words or
    names merely containing BAR are untouched).

    The logical order of the sequence is REVERSED on purpose.
    The panel text around the symbols is Persian (RTL) and emoji
    are bidi-neutral, so Telegram lays the sequence out
    right-to-left: score 12 (reels 7 🍋 BAR) showed BAR 🍋 7 and
    the BAR letters themselves as RAB (Saeed 2026-12-22 01:25
    screenshot). Wrapping the sequence in an LTR isolate
    (U+2066..U+2069, commit 8bece64) had NO effect on Saeed's
    Android Telegram client in his live test at 01:29 the same
    night — symbols still reversed, BAR still RAB — so control
    characters cannot be relied on here. Instead the tokens are
    written in reverse logical order (and BAR's letters too, via
    BAR_DISPLAY), so the RTL rendering flips them back and the
    visual result reads exactly like the slot reels, left to
    right, BAR as B-A-R. premium.py matches the reversed BAR
    sequence and attaches each premium letter to its own emoji
    fallback, so entity offsets stay exact."""
    raw = [tok for tok in (symbols_text or "").split(" ") if tok]
    tokens = [BAR_DISPLAY if tok == "BAR" else tok for tok in raw]
    # Only slot reels are reversed; other games' symbols_text
    # (coin "🪙 شیر", dice "🎲 5") keeps its logical order.
    if raw and all(tok in SYMBOLS for tok in raw):
        tokens.reverse()
    return " ".join(tokens)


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
        return display_symbols_text(
            first.get("symbols_text")
            or " ".join(first.get("symbols", [])))
    return ""


def score_line(rounds: list) -> str:
    if not rounds:
        return "امتیاز: ..."
    first = rounds[0]
    if isinstance(first, dict):
        return (f"امتیاز: {first['score']} | "
                f"{display_symbols_text(first.get('symbols_text', ''))}")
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


def forfeit_winners(players: list[dict], mode: str) -> list[dict]:
    """Winners when a playing table expires with non-throwers
    (Saeed, 2026-12-18 msg 2467: «اره تاییده»).

    Only players who threw (non-empty rounds) can win; non-throwers
    forfeit their entry. Returns [] when nobody threw (caller
    refunds everyone) or when everybody threw (not an expiry
    forfeit — the normal finish path decides). Ties among the top
    throwers split the payout (refund-all would wrongly refund the
    forfeiter). 2v2: team score counts throwers only; only throwers
    of the winning team(s) are paid, so a non-thrower never profits
    from a teammate's score."""
    throwers = [p for p in players if p.get("rounds")]
    if not throwers or len(throwers) == len(players):
        return []
    if mode == "2v2":
        team_scores: dict = {}
        for p in players:
            team_scores.setdefault(p["team"], 0)
        for p in throwers:
            team_scores[p["team"]] += p["total_score"]
        best = max(team_scores.values())
        winning = {t for t, sc in team_scores.items() if sc == best}
        return [p for p in throwers if p["team"] in winning]
    best = max(p["total_score"] for p in throwers)
    return [p for p in throwers if p["total_score"] == best]
