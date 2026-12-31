"""Postgres access via asyncpg.

Why raw SQL + asyncpg instead of an ORM: the hot path (deduct entry,
join a table, pay a winner) must be a single atomic statement, so two
concurrent bets can never double-spend. Every balance change is
`UPDATE ... WHERE balance >= amount` and the caller checks rowcount.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

import asyncpg

from . import rules
from .wheel import forfeit_winners
from .config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    telegram_id BIGINT PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    balance BIGINT NOT NULL DEFAULT 0,
    bank_account TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Migration for DBs created before 2026-12-11 18:06 (Saeed: «تغییر شماره حساب» button).
ALTER TABLE users ADD COLUMN IF NOT EXISTS bank_account TEXT;
-- Daily bonus removed entirely (Saeed, 2026-12-14).
ALTER TABLE users DROP COLUMN IF EXISTS last_daily_at;

CREATE TABLE IF NOT EXISTS tables (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    chat_id BIGINT NOT NULL,
    creator_id BIGINT NOT NULL REFERENCES users(telegram_id),
    mode TEXT NOT NULL CHECK (mode IN ('2', '3', '2v2')),
    entry_amount BIGINT NOT NULL CHECK (entry_amount > 0),
    prize BIGINT NOT NULL CHECK (prize > 0),
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'playing', 'finished', 'cancelled', 'expired')),
    panel_message_id BIGINT,
    table_message_id BIGINT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tables_status_expires
    ON tables (status, expires_at);

CREATE TABLE IF NOT EXISTS table_players (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    table_id UUID NOT NULL REFERENCES tables(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(telegram_id),
    slot INT NOT NULL CHECK (slot >= 1 AND slot <= 4),
    team INT NOT NULL DEFAULT 1 CHECK (team IN (1, 2)),
    rounds JSONB NOT NULL DEFAULT '[]'::jsonb,
    total_score INT NOT NULL DEFAULT 0,
    joined_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (table_id, user_id),
    UNIQUE (table_id, slot)
);
CREATE INDEX IF NOT EXISTS idx_players_table ON table_players (table_id);

CREATE TABLE IF NOT EXISTS transactions (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(telegram_id),
    table_id UUID REFERENCES tables(id),
    kind TEXT NOT NULL,
    amount BIGINT NOT NULL,
    balance_after BIGINT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_tx_user ON transactions (user_id, created_at DESC);

-- Deposit claims (Saeed, 2026-12-12 ~17:08 Tehran): a player deposits
-- via the separate Meowie bank bot (card-to-card to the intermediary
-- account), then replies to Meowie's successful receipt with
-- «ثبت تراکنش». The casino bot reads the amount off that receipt and
-- credits it ONCE — this table is the double-claim guard: one row per
-- (chat, receipt message), so the same receipt can never be credited
-- twice, by the same player or anyone else.
CREATE TABLE IF NOT EXISTS deposit_claims (
    id BIGSERIAL PRIMARY KEY,
    chat_id BIGINT NOT NULL,
    receipt_message_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL REFERENCES users(telegram_id),
    amount BIGINT NOT NULL CHECK (amount > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (chat_id, receipt_message_id)
);
-- One credit per actual transfer, not just per panel message: the
-- «تراکنش‌های اخیر» panel can be reposted, so the transfer's own
-- date+time+amount+source hash (tx_key) is unique too (2026-12-15).
ALTER TABLE deposit_claims ADD COLUMN IF NOT EXISTS tx_key TEXT;
DROP INDEX IF EXISTS idx_deposit_claims_tx_key;
-- Meowie edits the SAME panel message for every new transfer, so
-- (chat, message) uniqueness blocks legitimate later deposits on
-- that panel (Saeed, 2026-12-15 02:26: new 5,000,000 transfer,
-- bot said «قبلاً شارژ شده»). The tx_key count guard is the real
-- duplicate check now.
ALTER TABLE deposit_claims
    DROP CONSTRAINT IF EXISTS deposit_claims_chat_id_receipt_message_id_key;
CREATE INDEX IF NOT EXISTS idx_deposit_claims_tx_key
    ON deposit_claims (tx_key) WHERE tx_key IS NOT NULL;
-- Second identity of the same transfer (2026-12-31): the receipt
-- path and the «تراکنش های اخیر» panel path share the
-- balance-after key, the panel also carries the datetime key.
-- Both are stored and both are checked, so receipt-then-panel
-- (or panel-then-receipt) cannot credit one transfer twice.
ALTER TABLE deposit_claims ADD COLUMN IF NOT EXISTS tx_key2 TEXT;
CREATE INDEX IF NOT EXISTS idx_deposit_claims_tx_key2
    ON deposit_claims (tx_key2) WHERE tx_key2 IS NOT NULL;

-- Admin panel (Saeed, 2026-12-11 ~21:11 Tehran): bot admins set from
-- the /admin panel. The owner (OWNER_ID) is NOT in this table — he
-- always has admin access and can never be removed from here.
CREATE TABLE IF NOT EXISTS admins (
    telegram_id BIGINT PRIMARY KEY,
    added_by BIGINT NOT NULL,
    added_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Tiny key/value store for bot-wide switches that must survive a
-- restart (maintenance mode). One row per key.
CREATE TABLE IF NOT EXISTS bot_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Withdrawal review (admin panel expansion, Saeed 2026-12-11 ~21:31):
-- a withdrawal is a transactions row of kind 'withdraw'; its review
-- state lives on the same row. NULL = still pending review.
ALTER TABLE transactions ADD COLUMN IF NOT EXISTS review_status TEXT
    CHECK (review_status IS NULL OR review_status IN ('approved', 'rejected'));
ALTER TABLE transactions ADD COLUMN IF NOT EXISTS reviewed_by BIGINT;
ALTER TABLE transactions ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ;

-- Withdrawal request numbers (Saeed, 2026-12-12 ~00:16 Tehran):
-- withdrawal requests are numbered sequentially from #1 — NOT the
-- transactions id (a BIGSERIAL shared by entries, wins, refunds...,
-- which is why the old numbers looked like 2577). A dedicated
-- sequence hands out the numbers; the number is stored on the
-- transactions row so the admin panel and the user-facing message
-- show the same #N. Rows created before this column existed keep
-- withdraw_no NULL (they never showed a number anywhere).
CREATE SEQUENCE IF NOT EXISTS withdraw_no_seq START WITH 1;
ALTER TABLE transactions ADD COLUMN IF NOT EXISTS withdraw_no BIGINT;

-- Banned users (admin panel expansion, Saeed 2026-12-11 ~21:31).
-- A banned user cannot play, join, spin or use the bank; admins can
-- still open the panel (the ban is about playing, not admin work).
-- Profile/history/tickets + mini games (Saeed, 2026-12-12 ~09:31;
-- coin flip removed ~09:39, restored ~09:42 with bowling /
-- basketball / dart added): tables.game distinguishes wheel /
-- dice / bowling / basketball / dart / coin duels (same entry,
-- join, 90/10 payout and tie-refund machinery). coin_side is the
-- table creator's pick (شیر/خط); the joiner gets the other side.
ALTER TABLE tables ADD COLUMN IF NOT EXISTS game TEXT NOT NULL DEFAULT 'wheel';
ALTER TABLE tables ADD COLUMN IF NOT EXISTS coin_side TEXT;
-- Playing-table timeout (2026-12-14): a filled table whose player
-- never spins/throws must not lock entries forever. playing_started_at
-- is stamped when the table fills; the expiry job refunds playing
-- tables older than TABLE_TTL_SECONDS from that stamp. Legacy rows
-- already 'playing' at deploy get now() once (grace period, not an
-- instant refund of a game that may have just started).
ALTER TABLE tables ADD COLUMN IF NOT EXISTS playing_started_at TIMESTAMPTZ;
UPDATE tables SET playing_started_at = now()
 WHERE status = 'playing' AND playing_started_at IS NULL;
-- Withdrawal fee actually charged, frozen at request time so the
-- owner credit on approval matches what the player was quoted even
-- if the fee setting changes in between (2026-12-14).
ALTER TABLE transactions ADD COLUMN IF NOT EXISTS fee_amount BIGINT;
CREATE TABLE IF NOT EXISTS support_tickets (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(telegram_id),
    message TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'answered', 'closed')),
    admin_reply TEXT,
    answered_by BIGINT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    answered_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_tickets_status ON support_tickets (status, created_at DESC);

CREATE TABLE IF NOT EXISTS banned_users (
    telegram_id BIGINT PRIMARY KEY,
    reason TEXT,
    banned_by BIGINT NOT NULL,
    banned_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Bank-panel ownership (Saeed 2026-12-31): Telegram Bot API never
-- nests reply_to_message, so a player's «ثبت حساب» reply to the
-- Meowie panel arrives WITHOUT the panel's own reply chain and
-- ownership cannot be read off the update. When this bot directly
-- sees the bank bot's panel replying to a player, remember which
-- player that panel belongs to; register_account_cmd then checks
-- ownership against this mapping instead of the missing chain.
CREATE TABLE IF NOT EXISTS bank_panel_owners (
    chat_id BIGINT NOT NULL,
    panel_message_id BIGINT NOT NULL,
    owner_telegram_id BIGINT NOT NULL,
    seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (chat_id, panel_message_id)
);

-- Starting balance removed (Saeed, 2026-12-12 ~17:18 Tehran):
-- «اون ۱۰ هزارتارو برای هیچ کاربری تو موجودیش نیاره و موجودی
-- اولیه کاربر صفر باشه». New users start at 0 (config.start_balance
-- is hard-coded 0, column DEFAULT 0 above). Existing users already
-- carry the old 10,000 seed, so remove it ONCE: subtract 10,000
-- from every existing balance, floored at 0 (a user who only ever
-- had the seed goes 10,000 -> 0; a user who deposited 20,000,000
-- goes 20,010,000 -> 20,000,000, i.e. only the seed is taken, real
-- deposits/winnings stay). Guarded by a bot_settings marker so a
-- restart/redeploy never subtracts it twice from users created
-- after this migration (they start at 0 anyway).
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM bot_settings
                   WHERE key = 'start_balance_10k_removed_2026_12_12') THEN
        UPDATE users
           SET balance = GREATEST(balance - 10000, 0),
               updated_at = now()
         WHERE balance > 0;
        INSERT INTO bot_settings (key, value)
        VALUES ('start_balance_10k_removed_2026_12_12', 'done');
    END IF;
END $$;

"""

_pool: Optional[asyncpg.Pool] = None


async def init_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(settings.database_url, min_size=2, max_size=20)
        async with _pool.acquire() as conn:
            await conn.execute(SCHEMA)
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def pool() -> asyncpg.Pool:
    assert _pool is not None, "DB pool not initialised — call init_pool() first"
    return _pool


# --- users -----------------------------------------------------------------

async def ensure_user(telegram_id: int, username: str | None, first_name: str | None) -> dict:
    """Get or create a user. New users start at 0 (Saeed, 2026-12-12)."""
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO users (telegram_id, username, first_name, balance)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (telegram_id) DO UPDATE
              SET username = EXCLUDED.username,
                  first_name = EXCLUDED.first_name,
                  updated_at = now()
            RETURNING telegram_id, username, first_name, balance, bank_account
            """,
            telegram_id, username, first_name, settings.start_balance,
        )
        return dict(row)


async def set_bank_account(telegram_id: int, account: str) -> bool:
    """Save the player's own (registered) bank account number.

    Added 2026-12-11 ~18:06 Tehran for the «تغییر شماره حساب» button
    in the casino bot's `بانک` panel (Saeed). This is the player's
    account — card-to-card must come from it — NOT the intermediary
    account (445566778899) shown in the deposit guide.
    """
    if account in (settings.bank_account_number, "445566778899"):
        return False  # the intermediary is never a player's own account
    # SECURITY (audit 2026-12-18): one account = one player. A
    # second player registering someone else's account number
    # could claim that player's forwarded deposit panel first.
    async with pool().acquire() as conn:
        async with conn.transaction():
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtext($1))",
                f"bank_account:{account}")
            owner = await conn.fetchval(
                "SELECT telegram_id FROM users"
                " WHERE bank_account = $1 AND telegram_id <> $2",
                account, telegram_id)
            if owner is not None:
                return False
            await conn.execute(
                "UPDATE users SET bank_account = $2, updated_at = now()"
                " WHERE telegram_id = $1",
                telegram_id, account,
            )
            return True


async def record_bank_panel_owner(chat_id: int, panel_message_id: int,
                                  owner_telegram_id: int) -> None:
    """Remember which player a directly-seen Meowie panel belongs to.

    First sighting wins: a panel message id in a chat is one fixed
    message, so its owner never legitimately changes; later edits
    of the same panel must not reassign it to someone else.
    """
    async with pool().acquire() as conn:
        await conn.execute(
            "INSERT INTO bank_panel_owners"
            " (chat_id, panel_message_id, owner_telegram_id)"
            " VALUES ($1, $2, $3)"
            " ON CONFLICT (chat_id, panel_message_id) DO NOTHING",
            chat_id, panel_message_id, owner_telegram_id)


async def bank_panel_owner(chat_id: int,
                           panel_message_id: int) -> int | None:
    """Owner telegram_id recorded for a bank panel, or None."""
    async with pool().acquire() as conn:
        owner = await conn.fetchval(
            "SELECT owner_telegram_id FROM bank_panel_owners"
            " WHERE chat_id = $1 AND panel_message_id = $2",
            chat_id, panel_message_id)
        return int(owner) if owner is not None else None


async def get_balance(telegram_id: int) -> int:
    async with pool().acquire() as conn:
        row = await conn.fetchrow("SELECT balance FROM users WHERE telegram_id = $1", telegram_id)
        return int(row["balance"]) if row else 0


async def deduct(telegram_id: int, amount: int, kind: str, table_id: UUID | None = None) -> int | None:
    """Atomically deduct `amount` if the balance covers it.

    Returns the new balance, or None if funds are insufficient.
    This single statement is the double-spend guard.
    """
    if amount <= 0:
        return None  # a negative "deduct" would mint balance
    async with pool().acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                UPDATE users SET balance = balance - $2, updated_at = now()
                WHERE telegram_id = $1 AND balance >= $2
                RETURNING balance
                """,
                telegram_id, amount,
            )
            if row is None:
                return None
            new_balance = int(row["balance"])
            await conn.execute(
                "INSERT INTO transactions (user_id, table_id, kind, amount, balance_after)"
                " VALUES ($1, $2, $3, $4, $5)",
                telegram_id, table_id, kind, -amount, new_balance,
            )
            return new_balance


async def credit(telegram_id: int, amount: int, kind: str, table_id: UUID | None = None) -> int:
    if amount <= 0:
        raise ValueError("credit amount must be positive")
    async with pool().acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                "UPDATE users SET balance = balance + $2, updated_at = now()"
                " WHERE telegram_id = $1 RETURNING balance",
                telegram_id, amount,
            )
            new_balance = int(row["balance"])
            await conn.execute(
                "INSERT INTO transactions (user_id, table_id, kind, amount, balance_after)"
                " VALUES ($1, $2, $3, $4, $5)",
                telegram_id, table_id, kind, amount, new_balance,
            )
            return new_balance


async def find_user_by_payer(payer: dict) -> dict | None:
    """Casino user matching a receipt's STRONG payer identity only:
    labelled telegram_id, or source account == registered account.
    Name/@username never match (rename/recycled-username spoof —
    final audit 2026-12-18); ambiguous receipts go to manual
    owner approval instead of auto-charging a guessed payer."""
    async with pool().acquire() as conn:
        if payer.get("account"):
            row = await conn.fetchrow(
                "SELECT * FROM users WHERE bank_account = $1",
                payer["account"])
            if row:
                return dict(row)
            if payer.get("telegram_id") is None:
                return None
        if payer.get("telegram_id") is not None:
            row = await conn.fetchrow(
                "SELECT * FROM users WHERE telegram_id = $1",
                int(payer["telegram_id"]))
            if row:
                return dict(row)
    return None


async def claim_deposit(telegram_id: int, chat_id: int,
                        receipt_message_id: int, amount: int,
                        tx_key: str | None = None, tx_limit: int = 1,
                        tx_keys=None) -> int | None:
    """Credit a Meowie card-to-card deposit claimed via «ثبت تراکنش».

    Atomic: the deposit_claims row, the balance UPDATE and the
    ledger row all land together. Returns the new balance, or
    None when this transfer was already claimed (nothing is
    credited in that case). tx_keys is the list of
    (key, limit) identities of the SAME transfer (balance-after
    key shared by receipt and panel, datetime key from the
    panel); a claim is a duplicate when ANY identity already
    reached its limit. Both keys are stored (tx_key/tx_key2) so
    the other path dedupes against this claim too."""
    if amount <= 0:
        return None
    keys = list(tx_keys) if tx_keys else \
        ([(tx_key, tx_limit)] if tx_key else [])
    async with pool().acquire() as conn:
        async with conn.transaction():
            if keys:
                for key, _limit in sorted(keys):
                    await conn.execute(
                        "SELECT pg_advisory_xact_lock(hashtext($1))",
                        key)
                for key, limit in keys:
                    claimed = await conn.fetchval(
                        "SELECT count(*) FROM deposit_claims"
                        " WHERE tx_key = $1 OR tx_key2 = $1", key)
                    if claimed >= max(1, limit):
                        return None
            else:
                # No identity read (truncated panel): fall back to
                # one claim per panel message. Lock that message
                # first (Saeed 2026-12-31, concurrent players):
                # the (chat, message) unique constraint was dropped
                # for edited panels, so without the lock two
                # simultaneous claims both pass the exists check
                # and credit twice.
                await conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtext($1))",
                    f"deposit-msg:{chat_id}:{receipt_message_id}")
                exists = await conn.fetchval(
                    "SELECT 1 FROM deposit_claims WHERE chat_id = $1 "
                    "AND receipt_message_id = $2",
                    chat_id, receipt_message_id)
                if exists:
                    return None
            claim = await conn.fetchrow(
                "INSERT INTO deposit_claims"
                " (chat_id, receipt_message_id, user_id, amount,"
                "  tx_key, tx_key2)"
                " VALUES ($1, $2, $3, $4, $5, $6)"
                " ON CONFLICT DO NOTHING"
                " RETURNING id",
                chat_id, receipt_message_id, telegram_id, amount,
                keys[0][0] if keys else None,
                keys[1][0] if len(keys) > 1 else None,
            )
            if claim is None:
                return None
            row = await conn.fetchrow(
                "UPDATE users SET balance = balance + $2, updated_at = now()"
                " WHERE telegram_id = $1 RETURNING balance",
                telegram_id, amount,
            )
            new_balance = int(row["balance"])
            await conn.execute(
                "INSERT INTO transactions (user_id, kind, amount, balance_after)"
                " VALUES ($1, 'deposit', $2, $3)",
                telegram_id, amount, new_balance,
            )
            return new_balance


async def deposit_tx_claimed(tx_keys) -> bool:
    """True when any identity of this transfer already credited
    up to its limit (same guard as claim_deposit, read-only).
    «ثبت تراکنش» checks this before asking the owner, so an
    already-credited transfer answers «قبلاً شارژ شده» instead
    of opening a second manual request."""
    keys = list(tx_keys or [])
    if not keys:
        return False
    async with pool().acquire() as conn:
        for key, limit in keys:
            claimed = await conn.fetchval(
                "SELECT count(*) FROM deposit_claims"
                " WHERE tx_key = $1 OR tx_key2 = $1", key)
            if claimed >= max(1, limit):
                return True
    return False


async def deposit_claim_exists(chat_id: int, receipt_message_id: int) -> bool:
    """True when this panel/receipt message already credited once.

    The reply_to text Telegram hands the bot is Meowie's pre-edit
    guide panel, so a second «ثبت تراکنش» cannot re-read the amount
    to discover the duplicate — check the claim row instead and
    say «تکراری» rather than the unreadable-panel error
    (Saeed screenshot, 2026-12-15 02:02 Tehran).
    """
    async with pool().acquire() as conn:
        return bool(await conn.fetchval(
            "SELECT 1 FROM deposit_claims"
            " WHERE chat_id = $1 AND receipt_message_id = $2",
            chat_id, receipt_message_id))


async def adjust_balance(telegram_id: int, delta: int) -> int | None:
    """Owner balance correction («اصلاح موجودی -6m», 2026-12-15).

    Atomic; refuses to drive a balance below zero. Ledger row kind
    'admin_adjust' so the correction is visible in history/backup.
    """
    async with pool().acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                "UPDATE users SET balance = balance + $2, "
                "updated_at = now() WHERE telegram_id = $1 "
                "AND balance + $2 >= 0 RETURNING balance",
                telegram_id, delta)
            if row is None:
                return None
            new_balance = int(row["balance"])
            await conn.execute(
                "INSERT INTO transactions "
                "(user_id, kind, amount, balance_after) "
                "VALUES ($1, 'admin_adjust', $2, $3)",
                telegram_id, delta, new_balance)
            return new_balance


async def withdraw_deduct(telegram_id: int, amount: int) -> tuple[int, int, int] | None:
    """Deduct a withdrawal amount and register the request, atomically.

    Same double-spend guard as deduct(): the balance UPDATE only
    succeeds when the balance covers the amount. In the SAME
    transaction the next sequential withdrawal number is taken from
    withdraw_no_seq (starts at #1 — Saeed, 2026-12-12 ~00:16
    Tehran: numbers must be sequential from #1, NOT the shared
    transactions id, which is why old numbers looked like 2577)
    and stored on the transactions row. The withdrawal fee in
    force right now is frozen onto the row (fee_amount) so approval
    can credit exactly that fee to the owner later. Returns
    (new_balance, withdraw_no, fee_amount), or None when funds are
    insufficient — in that case no number is consumed and no row
    is written.
    """
    if amount <= 0:
        return None
    async with pool().acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                UPDATE users SET balance = balance - $2, updated_at = now()
                WHERE telegram_id = $1 AND balance >= $2
                RETURNING balance
                """,
                telegram_id, amount,
            )
            if row is None:
                return None
            new_balance = int(row["balance"])
            withdraw_no = await conn.fetchval("SELECT nextval('withdraw_no_seq')")
            stored_fee = await conn.fetchval(
                "SELECT value FROM bot_settings WHERE key = 'withdraw_fee'")
            fee_amount = rules.withdraw_fee_amount(
                (stored_fee or settings.withdraw_fee or "").strip() or None,
                amount)
            await conn.execute(
                "INSERT INTO transactions"
                " (user_id, kind, amount, balance_after, withdraw_no, fee_amount)"
                " VALUES ($1, 'withdraw', $2, $3, $4, $5)",
                telegram_id, -amount, new_balance, int(withdraw_no),
                fee_amount,
            )
            return new_balance, int(withdraw_no), fee_amount


async def _credit_locked(conn, balances: dict[int, int], user_id: int,
                         amount: int, kind: str,
                         table_id: UUID | None = None) -> None:
    """Credit inside an open transaction whose user rows are locked.

    ``balances`` is the locked snapshot; it is updated in place so
    several credits to the same user (e.g. owner wins his own table
    AND receives its commission) chain balance_after correctly.
    The user row must already exist (callers ensure the owner row).
    """
    if amount <= 0:
        return
    balances[user_id] = balances.get(user_id, 0) + amount
    await conn.execute(
        "UPDATE users SET balance = $2, updated_at = now()"
        " WHERE telegram_id = $1", user_id, balances[user_id])
    await conn.execute(
        "INSERT INTO transactions (user_id, table_id, kind, amount, balance_after)"
        " VALUES ($1, $2, $3, $4, $5)",
        user_id, table_id, kind, amount, balances[user_id])


async def _lock_users(conn, user_ids: list[int]) -> dict[int, int]:
    """Lock user rows in telegram_id order (deadlock-free) and
    return {telegram_id: balance}. Missing ids are absent."""
    rows = await conn.fetch(
        "SELECT telegram_id, balance FROM users"
        " WHERE telegram_id = ANY($1) ORDER BY telegram_id FOR UPDATE",
        sorted(set(user_ids)))
    return {int(r["telegram_id"]): int(r["balance"]) for r in rows}


async def transfer(sender_id: int, recipient_id: int, amount: int,
                   fee: int) -> tuple[int, int] | None:
    """Move میو پوینت from one player to another, atomically.

    Saeed, 2026-12-12 ~08:48 Tehran: «انتقال میو پوینت 10م» as a
    reply to the recipient — the recipient gets the FULL amount and
    the fee (10%) is charged on top to the sender, so the sender
    is deducted amount + fee in total.

    Both user rows are locked FOR UPDATE in telegram_id order
    (so two opposite-direction transfers can never deadlock), the
    sender's balance is checked against amount + fee under that
    lock — the same double-spend guard as deduct() /
    withdraw_deduct(), just spanning two rows — and only then are
    both balances updated, all in ONE transaction. Returns
    (sender_new_balance, recipient_new_balance), or None when the
    sender cannot cover amount + fee (nothing is deducted then).
    Both users must already exist (handlers ensure_user() first);
    a missing row raises ValueError.

    The fee does not vanish: it is credited to the OWNER in the
    same transaction (kind 'transfer_fee_income'; the sender's
    'transfer_fee' debit row stays). Pot math for the players is
    unchanged — sender pays amount+fee, recipient gets amount.

    Ledger rows use kinds 'transfer_out' / 'transfer_fee' /
    'transfer_in' — deliberately NOT 'entry' / 'win', so transfers
    never pollute the leaderboard (شکارچی‌های برد counts 'win',
    دل‌گنده‌ها counts 'entry', پرقمارترین‌ها counts table_players)
    or the admin entry-volume stat. میولدارها is balance-based and
    naturally reflects transfers.
    """
    if amount <= 0 or fee < 0 or sender_id == recipient_id:
        # Self-transfer would overwrite the debit with the credit
        # update and mint amount-fee (final audit 2026-12-18).
        return None
    total = amount + fee
    async with pool().acquire() as conn:
        async with conn.transaction():
            if fee:
                # Owner row must exist to receive the fee.
                await conn.execute(
                    "INSERT INTO users (telegram_id, balance) VALUES ($1, 0)"
                    " ON CONFLICT (telegram_id) DO NOTHING",
                    settings.owner_id)
            balances = await _lock_users(
                conn, [sender_id, recipient_id, settings.owner_id])
            if sender_id not in balances or recipient_id not in balances:
                raise ValueError("user_not_found")
            if balances[sender_id] < total:
                return None
            sender_balance = balances[sender_id] - total
            recipient_balance = balances[recipient_id] + amount
            await conn.execute(
                "UPDATE users SET balance = $2, updated_at = now()"
                " WHERE telegram_id = $1",
                sender_id, sender_balance,
            )
            await conn.execute(
                "UPDATE users SET balance = $2, updated_at = now()"
                " WHERE telegram_id = $1",
                recipient_id, recipient_balance,
            )
            # balance_after keeps a running ledger: after the amount
            # part, then after the fee part.
            await conn.execute(
                "INSERT INTO transactions (user_id, kind, amount, balance_after)"
                " VALUES ($1, 'transfer_out', $2, $3)",
                sender_id, -amount, sender_balance + fee,
            )
            if fee:
                await conn.execute(
                    "INSERT INTO transactions (user_id, kind, amount, balance_after)"
                    " VALUES ($1, 'transfer_fee', $2, $3)",
                    sender_id, -fee, sender_balance,
                )
            await conn.execute(
                "INSERT INTO transactions (user_id, kind, amount, balance_after)"
                " VALUES ($1, 'transfer_in', $2, $3)",
                recipient_id, amount, recipient_balance,
            )
            if fee:
                # balances[] still holds pre-transfer snapshots for
                # sender/recipient; sync them before the owner credit
                # so balance_after chains if owner is a party.
                balances[sender_id] = sender_balance
                balances[recipient_id] = recipient_balance
                await _credit_locked(conn, balances, settings.owner_id,
                                     fee, "transfer_fee_income")
            return sender_balance, recipient_balance



# --- tables ----------------------------------------------------------------

def _table_dict(row: asyncpg.Record) -> dict:
    d = dict(row)
    d["id"] = str(d["id"])
    return d


async def _active_table_id(conn, user_id: int):
    """Id of the user's one active (open/playing) table, or None.
    Saeed 2026-12-18: «یه بازیکن نباید همزمان بتونه تو ۲ تا میز
    بشینه وقتی بازیش تموم بتونه بره میز بعدی»."""
    return await conn.fetchval(
        "SELECT t.id FROM tables t"
        " JOIN table_players p ON p.table_id = t.id"
        " WHERE p.user_id = $1 AND t.status IN ('open', 'playing')"
        " ORDER BY t.created_at LIMIT 1", user_id)


async def create_table(chat_id: int, creator_id: int, mode: str, entry: int,
                       panel_message_id: int | None = None,
                       game: str = "wheel",
                       coin_side: str | None = None) -> dict:
    """Create an open table and deduct the creator's entry in one transaction.

    Prize: 2 players -> 2x entry, 3 players -> 3x entry,
    2 Vs 2 -> 4x entry (split between the two winners).
    """
    players = {"2": 2, "3": 3, "2v2": 4}[mode]
    if entry < settings.min_entry:
        raise ValueError("below_min_entry")
    prize = entry * players
    expires_at = datetime.now(timezone.utc).timestamp() + settings.table_ttl_seconds
    async with pool().acquire() as conn:
        async with conn.transaction():
            # One active table per player, race-safe: serialize this
            # user's create/join, then refuse a second active table
            # BEFORE any deduction.
            await conn.execute(
                "SELECT pg_advisory_xact_lock($1)", creator_id)
            if await _active_table_id(conn, creator_id) is not None:
                raise ValueError("already_at_table")
            # Deduct first — if this fails the table is never created.
            row = await conn.fetchrow(
                "UPDATE users SET balance = balance - $2, updated_at = now()"
                " WHERE telegram_id = $1 AND balance >= $2 RETURNING balance",
                creator_id, entry,
            )
            if row is None:
                raise ValueError("insufficient_balance")
            table = await conn.fetchrow(
                """
                INSERT INTO tables (chat_id, creator_id, mode, entry_amount, prize,
                                    status, panel_message_id, expires_at, game,
                                    coin_side)
                VALUES ($1, $2, $3, $4, $5, 'open', $6,
                        to_timestamp($7), $8, $9)
                RETURNING *
                """,
                chat_id, creator_id, mode, entry, prize, panel_message_id,
                expires_at, game, coin_side,
            )
            await conn.execute(
                "INSERT INTO transactions (user_id, table_id, kind, amount, balance_after)"
                " VALUES ($1, $2, 'entry', $3, $4)",
                creator_id, table["id"], -entry, int(row["balance"]),
            )
            await conn.execute(
                "INSERT INTO table_players (table_id, user_id, slot, team)"
                " VALUES ($1, $2, 1, 1)",
                table["id"], creator_id,
            )
            return _table_dict(table)


async def get_table(table_id: str) -> dict | None:
    async with pool().acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM tables WHERE id = $1", UUID(table_id))
        return _table_dict(row) if row else None


async def get_table_by_message(chat_id: int, message_id: int) -> dict | None:
    """Find a table by its table message — used for 🎰 dice replies."""
    async with pool().acquire() as conn:
        # Match the setup panel too: the panel is edited into the
        # table, and some paths keep only panel_message_id — a reply
        # to that message is still a reply to THIS table (Saeed
        # 2026-12-18 slot replies not read). Playing first, newest
        # first, so a stale finished table never shadows the live one.
        row = await conn.fetchrow(
            "SELECT * FROM tables WHERE chat_id = $1"
            " AND (table_message_id = $2 OR panel_message_id = $2)"
            " ORDER BY (status = 'playing') DESC, created_at DESC"
            " LIMIT 1",
            chat_id, message_id,
        )
        return _table_dict(row) if row else None


async def get_playing_tables_for_user(chat_id: int, user_id: int) -> list[dict]:
    """The user's 'playing' tables in this chat — dice fallback when
    the reply target does not match table_message_id (panel edited /
    announcement replied to), so a real throw is never silently lost."""
    async with pool().acquire() as conn:
        rows = await conn.fetch(
            "SELECT t.* FROM tables t"
            " JOIN table_players p ON p.table_id = t.id"
            " WHERE t.chat_id = $1 AND p.user_id = $2"
            " AND t.status = 'playing' ORDER BY t.created_at DESC",
            chat_id, user_id)
        return [_table_dict(r) for r in rows]


async def get_players(table_id: str) -> list[dict]:
    async with pool().acquire() as conn:
        rows = await conn.fetch(
            "SELECT * FROM table_players WHERE table_id = $1 ORDER BY slot",
            UUID(table_id),
        )
        return [dict(r, rounds=json.loads(r["rounds"])) for r in rows]


async def table_player_count(table_id: str) -> int:
    async with pool().acquire() as conn:
        return await conn.fetchval(
            "SELECT count(*) FROM table_players WHERE table_id = $1", UUID(table_id)
        )


async def required_players(mode: str) -> int:
    return {"2": 2, "3": 3, "2v2": 4}[mode]


async def join_table(table_id: str, user_id: int,
                     team: int | None = None) -> tuple[bool, str]:
    """Join an open table, deducting the entry. Returns (ok, reason).

    2v2: the joiner CHOOSES team 1 or 2 (Saeed, 2026-12-14) instead
    of being auto-assigned — team 1 takes slots 1-2, team 2 slots
    3-4, a full team returns 'team_full' and nothing is deducted.
    Other modes ignore ``team`` (team = slot, as before). When the
    last seat fills, status flips to 'playing' and
    playing_started_at is stamped for the playing-table timeout.
    """
    async with pool().acquire() as conn:
        async with conn.transaction():
            table = await conn.fetchrow(
                "SELECT * FROM tables WHERE id = $1 FOR UPDATE", UUID(table_id)
            )
            if table is None:
                return False, "not_found"
            if table["status"] != "open":
                return False, "not_open"
            if datetime.now(timezone.utc) >= table["expires_at"]:
                return False, "expired"
            existing = await conn.fetchrow(
                "SELECT 1 FROM table_players WHERE table_id = $1 AND user_id = $2",
                UUID(table_id), user_id,
            )
            if existing:
                return False, "already_joined"
            # One active table per player (Saeed 2026-12-18): refuse
            # joining a second table while another is open/playing.
            await conn.execute(
                "SELECT pg_advisory_xact_lock($1)", user_id)
            if await _active_table_id(conn, user_id) is not None:
                return False, "already_at_table"
            count = await conn.fetchval(
                "SELECT count(*) FROM table_players WHERE table_id = $1", UUID(table_id)
            )
            need = {"2": 2, "3": 3, "2v2": 4}[table["mode"]]
            if count >= need:
                return False, "full"
            # 2v2 team choice is validated BEFORE any deduction:
            # returning from inside the transaction commits it, so a
            # need_team/team_full return after deducting would take
            # the entry and seat nobody (fixed 2026-12-14).
            if table["mode"] == "2v2":
                if team not in (1, 2):
                    return False, "need_team"
                taken = {int(r["slot"]) for r in await conn.fetch(
                    "SELECT slot FROM table_players WHERE table_id = $1",
                    UUID(table_id))}
                free = [s for s in ((1, 2) if team == 1 else (3, 4))
                        if s not in taken]
                if not free:
                    return False, "team_full"
                slot = free[0]
            else:
                slot = count + 1
                team = 1  # non-2v2: schema team IN (1,2)
            row = await conn.fetchrow(
                "UPDATE users SET balance = balance - $2, updated_at = now()"
                " WHERE telegram_id = $1 AND balance >= $2 RETURNING balance",
                user_id, int(table["entry_amount"]),
            )
            if row is None:
                return False, "insufficient_balance"
            await conn.execute(
                "INSERT INTO transactions (user_id, table_id, kind, amount, balance_after)"
                " VALUES ($1, $2, 'entry', $3, $4)",
                user_id, UUID(table_id), -int(table["entry_amount"]), int(row["balance"]),
            )
            await conn.execute(
                "INSERT INTO table_players (table_id, user_id, slot, team)"
                " VALUES ($1, $2, $3, $4)",
                UUID(table_id), user_id, slot, team,
            )
            if count + 1 >= need:
                await conn.execute(
                    "UPDATE tables SET status = 'playing',"
                    " playing_started_at = now() WHERE id = $1", UUID(table_id)
                )
            return True, "joined"


async def record_spin(table_id: str, user_id: int, spin_result: dict) -> dict | None:
    """Record one player's single 🎰 slot spin.

    `spin_result` is wheel.spin_result(value): {"value", "score",
    "symbols", "symbols_text"}. Each player spins exactly ONCE — the
    the three empty reels are the slot's three reels, not three rounds.
    `rounds` stores a 1-element list with that dict, for backwards
    compatibility with the JSONB column. Returns player row or None
    if the player is not in the table or already spun.
    """
    async with pool().acquire() as conn:
        async with conn.transaction():
            # Lock the table row first (same order as the expiry
            # settle) and refuse throws on a closed/expired table:
            # a late throw must never land after forfeit settlement.
            table = await conn.fetchrow(
                "SELECT status, playing_started_at FROM tables"
                " WHERE id = $1 FOR UPDATE", UUID(table_id))
            if table is None or table["status"] != "playing":
                return None
            row = await conn.fetchrow(
                "SELECT * FROM table_players WHERE table_id = $1 AND user_id = $2 FOR UPDATE",
                UUID(table_id), user_id,
            )
            if row is None:
                return None
            rounds = json.loads(row["rounds"])
            if len(rounds) >= 1:
                return None
            rounds.append(spin_result)
            updated = await conn.fetchrow(
                "UPDATE table_players SET rounds = $3::jsonb, total_score = $4"
                " WHERE table_id = $1 AND user_id = $2 RETURNING *",
                UUID(table_id), user_id, json.dumps(rounds), int(spin_result["score"]),
            )
            return dict(updated, rounds=rounds)


async def clear_spin(table_id: str, user_id: int) -> None:
    """Reset a player's spin. Kept for compatibility — ties are
    refunded now, not re-spun (Saeed, 2026-12-11)."""
    async with pool().acquire() as conn:
        await conn.execute(
            "UPDATE table_players SET rounds = '[]'::jsonb, total_score = 0"
            " WHERE table_id = $1 AND user_id = $2",
            UUID(table_id), user_id,
        )


async def set_table_message(table_id: str, message_id: int) -> None:
    async with pool().acquire() as conn:
        await conn.execute(
            "UPDATE tables SET table_message_id = $2 WHERE id = $1", UUID(table_id), message_id
        )


async def set_table_status(table_id: str, status: str) -> None:
    async with pool().acquire() as conn:
        await conn.execute(
            "UPDATE tables SET status = $2 WHERE id = $1", UUID(table_id), status
        )


async def expired_tables() -> list[dict]:
    """Tables the expiry job must refund + close (2026-12-14).

    Two kinds: 'open' tables past their join TTL, and 'playing'
    tables whose players never spun/threw within TABLE_TTL_SECONDS
    of the table filling (playing_started_at) — without the second
    kind a non-spinning player locked everyone's entry forever.
    """
    async with pool().acquire() as conn:
        rows = await conn.fetch(
            "SELECT * FROM tables WHERE"
            " (status = 'open' AND expires_at <= now())"
            " OR (status = 'playing' AND playing_started_at IS NOT NULL"
            "     AND playing_started_at + ($1 || ' seconds')::interval <= now())",
            str(settings.table_ttl_seconds),
        )
        return [_table_dict(r) for r in rows]


async def expired_open_tables() -> list[dict]:
    """Back-compat alias: now also returns timed-out playing tables."""
    return await expired_tables()


async def refund_table_atomic(table_id: str, final_status: str,
                              from_statuses: tuple[str, ...]) -> list[int] | None:
    """Refund every player's entry + close the table, ONE transaction.

    The table row is locked and its status flipped only from one of
    ``from_statuses``; a second caller (expiry job racing a cancel,
    double tie handling) gets None and refunds nobody again. This
    replaces the old refund-then-set-status sequence, where two
    concurrent callers could both credit every player.
    Returns the refunded user ids, or None if already closed.
    """
    async with pool().acquire() as conn:
        async with conn.transaction():
            table = await conn.fetchrow(
                "SELECT * FROM tables WHERE id = $1 FOR UPDATE", UUID(table_id))
            if table is None or table["status"] not in from_statuses:
                return None
            players = await conn.fetch(
                "SELECT user_id FROM table_players WHERE table_id = $1 ORDER BY slot",
                UUID(table_id))
            await conn.execute(
                "UPDATE tables SET status = $2 WHERE id = $1",
                UUID(table_id), final_status)
            balances = await _lock_users(
                conn, [int(p["user_id"]) for p in players])
            refunded = []
            for p in players:
                uid = int(p["user_id"])
                if uid in balances:
                    await _credit_locked(
                        conn, balances, uid, int(table["entry_amount"]),
                        "refund", UUID(table_id))
                    refunded.append(uid)
            return refunded


async def cancel_table_if_no_throws(table_id: str) -> list[int] | None:
    """Creator cancel (Saeed, 2026-12-14 ~22:18 Tehran: «اما بازی
    شروع نشده»): a table that filled flips to 'playing' before
    anyone throws, and cancel then wrongly said «بازی شروع شده».
    Cancel is allowed while 'open', and while 'playing' as long as
    NO player has thrown/spun yet. Table + player rows are locked
    so a throw racing the cancel either lands first (cancel then
    refuses) or sees the cancelled table. Returns refunded ids,
    or None when cancel is no longer allowed."""
    async with pool().acquire() as conn:
        async with conn.transaction():
            table = await conn.fetchrow(
                "SELECT * FROM tables WHERE id = $1 FOR UPDATE",
                UUID(table_id))
            if table is None or table["status"] not in ("open", "playing"):
                return None
            players = await conn.fetch(
                "SELECT user_id, rounds FROM table_players"
                " WHERE table_id = $1 ORDER BY slot FOR UPDATE",
                UUID(table_id))
            if any(json.loads(p["rounds"]) for p in players):
                return None
            await conn.execute(
                "UPDATE tables SET status = 'cancelled' WHERE id = $1",
                UUID(table_id))
            balances = await _lock_users(
                conn, [int(p["user_id"]) for p in players])
            refunded = []
            for p in players:
                uid = int(p["user_id"])
                if uid in balances:
                    await _credit_locked(
                        conn, balances, uid, int(table["entry_amount"]),
                        "refund", UUID(table_id))
                    refunded.append(uid)
            return refunded


async def refund_table(table_id: str) -> list[int]:
    """Back-compat wrapper: refund an open/playing table as expired."""
    return await refund_table_atomic(
        table_id, "expired", ("open", "playing")) or []


async def finish_table_atomic(table_id: str, winner_ids: list[int],
                              amount_each: int, commission: int,
                              owner_id: int) -> bool:
    """Pay winners + credit the commission to the owner, ONE transaction.

    Guarded by the playing->finished flip under the table row lock:
    a second finish (double spin handler, expiry race, coin flip
    retry) returns False and pays nobody again. The 10% commission
    lands in the owner's balance with a 'commission' ledger row in
    the same transaction (2026-12-14) instead of vanishing.
    """
    async with pool().acquire() as conn:
        async with conn.transaction():
            table = await conn.fetchrow(
                "SELECT * FROM tables WHERE id = $1 FOR UPDATE", UUID(table_id))
            if table is None or table["status"] != "playing":
                return False
            players = {int(r["user_id"]) for r in await conn.fetch(
                "SELECT user_id FROM table_players WHERE table_id = $1",
                UUID(table_id))}
            if (not winner_ids or len(set(winner_ids)) != len(winner_ids)
                    or not set(winner_ids) <= players
                    or amount_each < 0 or commission < 0
                    or amount_each * len(winner_ids) + commission
                    != int(table["prize"])):
                return False
            await conn.execute(
                "UPDATE tables SET status = 'finished' WHERE id = $1",
                UUID(table_id))
            await conn.execute(
                "INSERT INTO users (telegram_id, balance) VALUES ($1, 0)"
                " ON CONFLICT (telegram_id) DO NOTHING", owner_id)
            balances = await _lock_users(conn, [*winner_ids, owner_id])
            for uid in winner_ids:
                if uid in balances:
                    await _credit_locked(conn, balances, uid, amount_each,
                                         "win", UUID(table_id))
            if commission > 0 and owner_id in balances:
                await _credit_locked(conn, balances, owner_id, commission,
                                     "commission", UUID(table_id))
            return True


async def settle_expired_table_atomic(table_id: str) -> dict | None:
    """Settle ONE expired table, ONE transaction (Saeed msg 2467).

    Open table, or playing with no throwers: refund everyone
    (unchanged). Playing with >=1 thrower and >=1 non-thrower:
    non-throwers forfeit their entry; the winner(s) among throwers
    only (wheel.forfeit_winners) split 90% of the pot, 10%
    commission to the owner — same split as a normal finish, so
    amount_each*len(winners)+commission == prize exactly.

    Table + player rows are locked FOR UPDATE and throwers are
    computed INSIDE the transaction, so a throw racing the expiry
    either lands first (and counts) or is refused by the
    record_spin/set_player_score status guard afterwards. The
    status flip under the lock makes a second settle (double
    expiry job) return None and pay nobody again.

    Returns {"outcome": "refund"|"forfeit", "players": [...],
    "winner_ids": [...], "forfeiter_ids": [...], "amount_each": int,
    "commission": int} or None when already closed/not expired.
    """
    async with pool().acquire() as conn:
        async with conn.transaction():
            table = await conn.fetchrow(
                "SELECT * FROM tables WHERE id = $1 FOR UPDATE",
                UUID(table_id))
            if table is None or table["status"] not in ("open", "playing"):
                return None
            rows = await conn.fetch(
                "SELECT * FROM table_players WHERE table_id = $1"
                " ORDER BY slot FOR UPDATE", UUID(table_id))
            players = [dict(r, rounds=json.loads(r["rounds"]))
                       for r in rows]
            winners = (forfeit_winners(players, table["mode"])
                       if table["status"] == "playing" else [])
            if not winners:
                await conn.execute(
                    "UPDATE tables SET status = 'expired' WHERE id = $1",
                    UUID(table_id))
                balances = await _lock_users(
                    conn, [int(p["user_id"]) for p in players])
                for p in players:
                    uid = int(p["user_id"])
                    if uid in balances:
                        await _credit_locked(
                            conn, balances, uid,
                            int(table["entry_amount"]), "refund",
                            UUID(table_id))
                return {"outcome": "refund", "players": players,
                        "winner_ids": [], "forfeiter_ids": [],
                        "amount_each": 0, "commission": 0}
            winner_ids = [int(w["user_id"]) for w in winners]
            forfeiter_ids = [int(p["user_id"]) for p in players
                             if not p["rounds"]]
            amount_each, commission = rules.payout_split(
                int(table["prize"]), settings.commission_percent,
                len(winner_ids))
            await conn.execute(
                "UPDATE tables SET status = 'finished' WHERE id = $1",
                UUID(table_id))
            await conn.execute(
                "INSERT INTO users (telegram_id, balance) VALUES ($1, 0)"
                " ON CONFLICT (telegram_id) DO NOTHING",
                settings.owner_id)
            balances = await _lock_users(
                conn, [*winner_ids, settings.owner_id])
            for uid in winner_ids:
                if uid in balances:
                    await _credit_locked(conn, balances, uid, amount_each,
                                         "win", UUID(table_id))
            if commission > 0 and settings.owner_id in balances:
                await _credit_locked(conn, balances, settings.owner_id,
                                     commission, "commission",
                                     UUID(table_id))
            return {"outcome": "forfeit", "players": players,
                    "winner_ids": winner_ids,
                    "forfeiter_ids": forfeiter_ids,
                    "amount_each": amount_each,
                    "commission": commission}


# --- admins + bot settings (admin panel, Saeed 2026-12-11) -----------------

async def list_admins() -> list[dict]:
    """All admins from the admins table (owner is NOT listed here —
    he always has access and is shown separately in the panel)."""
    async with pool().acquire() as conn:
        rows = await conn.fetch(
            "SELECT telegram_id, added_by, added_at FROM admins ORDER BY added_at"
        )
        return [dict(r) for r in rows]


async def is_admin_in_db(telegram_id: int) -> bool:
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            "SELECT 1 FROM admins WHERE telegram_id = $1", telegram_id
        )
        return row is not None


async def add_admin(telegram_id: int, added_by: int) -> bool:
    """Add an admin. Returns False if already an admin."""
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO admins (telegram_id, added_by) VALUES ($1, $2)"
            " ON CONFLICT (telegram_id) DO NOTHING RETURNING telegram_id",
            telegram_id, added_by,
        )
        return row is not None


async def remove_admin(telegram_id: int) -> bool:
    """Remove an admin. Returns False if they were not an admin."""
    async with pool().acquire() as conn:
        result = await conn.execute(
            "DELETE FROM admins WHERE telegram_id = $1", telegram_id
        )
        return result != "DELETE 0"


async def get_setting(key: str) -> str | None:
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            "SELECT value FROM bot_settings WHERE key = $1", key
        )
        return row["value"] if row else None


async def set_setting(key: str, value: str) -> None:
    async with pool().acquire() as conn:
        await conn.execute(
            "INSERT INTO bot_settings (key, value) VALUES ($1, $2)"
            " ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value,"
            " updated_at = now()",
            key, value,
        )


async def delete_setting(key: str) -> None:
    """Remove a bot_settings row (used to unset a value)."""
    async with pool().acquire() as conn:
        await conn.execute("DELETE FROM bot_settings WHERE key = $1", key)


# --- withdrawal fee ------------------------------------------------------
# Saeed, 2026-12-12: the withdrawal fee is FIXED at 250,000
# میو پوینت (set ~00:20 Tehran, default in config). It is stored
# as a RAW STRING as Saeed confirms it (e.g. "50000" or "1%").
# The admin-panel setting wins over the env var; when neither is
# set (empty) the getter returns None and the bot shows
# «تعیین نشده».

async def get_withdraw_fee() -> str:
    # Fixed at 250,000 everywhere (Saeed, 2026-12-17): a stored
    # bot_settings value or env var can never override it, so no
    # other fee value can appear in any panel or deduction.
    return "250000"


async def set_withdraw_fee(value: str | None = None) -> None:
    # Kept for the admin panel flow; always stores the fixed fee.
    await set_setting("withdraw_fee", "250000")


async def maintenance_on() -> bool:
    """True when maintenance mode is on (persisted in bot_settings,
    so it survives a bot restart)."""
    return await get_setting("maintenance") == "1"


async def set_maintenance(on: bool) -> None:
    await set_setting("maintenance", "1" if on else "0")


async def admin_stats() -> dict:
    """Numbers for the admin panel's «وضعیت هاست» screen."""
    async with pool().acquire() as conn:
        users = await conn.fetchval("SELECT count(*) FROM users")
        open_tables = await conn.fetchval(
            "SELECT count(*) FROM tables WHERE status = 'open'")
        playing = await conn.fetchval(
            "SELECT count(*) FROM tables WHERE status = 'playing'")
        volume = await conn.fetchval(
            "SELECT COALESCE(SUM(-amount), 0) FROM transactions"
            " WHERE kind = 'entry'")
        withdraws = await conn.fetchval(
            "SELECT count(*) FROM transactions WHERE kind = 'withdraw'")
        return {
            "users": int(users),
            "open_tables": int(open_tables),
            "playing_tables": int(playing),
            "total_entry_volume": int(volume),
            "withdrawals": int(withdraws),
        }


async def recent_withdrawals(limit: int = 5) -> list[dict]:
    """Latest withdrawals (already deducted, awaiting admin review).

    Withdrawals have their review state on the transactions row
    itself (review_status NULL = pending, 'approved' / 'rejected'
    after an admin decides — see review_withdrawal). The row id is
    returned so the panel can render ✅ / ❌ buttons per withdrawal.
    """
    async with pool().acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, user_id, amount, balance_after, created_at,"
            " withdraw_no, review_status, reviewed_by, reviewed_at"
            " FROM transactions WHERE kind = 'withdraw'"
            " ORDER BY created_at DESC LIMIT $1",
            limit,
        )
        return [dict(r) for r in rows]


async def review_withdrawal(tx_id: int, admin_id: int, approve: bool) -> dict | None:
    """Approve or reject a pending withdrawal, atomically.

    The status flip (pending -> approved/rejected) is a single
    UPDATE guarded by `review_status IS NULL`, so two admins can
    never review the same withdrawal twice. On reject the deducted
    amount is refunded to the player's balance in the SAME
    transaction (kind 'withdraw_refund') — a second reject is a
    no-op and can never refund twice. Returns the reviewed row
    (with the refunded balance on reject), or None if it was
    already reviewed / not found.
    """
    async with pool().acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                "UPDATE transactions"
                " SET review_status = $2, reviewed_by = $3, reviewed_at = now()"
                " WHERE id = $1 AND kind = 'withdraw' AND review_status IS NULL"
                " RETURNING id, user_id, amount, balance_after, fee_amount",
                tx_id, "approved" if approve else "rejected", admin_id,
            )
            if row is None:
                return None
            out = dict(row)
            if approve:
                # The withdrawal fee goes to the owner in the same
                # transaction (2026-12-14) instead of vanishing. It
                # is fixed at 250,000 everywhere (Saeed, 2026-12-17),
                # even for rows frozen before that correction.
                fee = rules.withdraw_fee_amount(None, -int(row["amount"]))
                if fee > 0:
                    await conn.execute(
                        "INSERT INTO users (telegram_id, balance) VALUES ($1, 0)"
                        " ON CONFLICT (telegram_id) DO NOTHING", settings.owner_id)
                    balances = await _lock_users(conn, [settings.owner_id])
                    await _credit_locked(conn, balances, settings.owner_id,
                                         fee, "withdraw_fee_income")
                out["fee_to_owner"] = fee
            if not approve:
                refund = -int(row["amount"])  # stored negative at deduct time
                new_bal = await conn.fetchval(
                    "UPDATE users SET balance = balance + $2, updated_at = now()"
                    " WHERE telegram_id = $1 RETURNING balance",
                    int(row["user_id"]), refund,
                )
                await conn.execute(
                    "INSERT INTO transactions (user_id, kind, amount, balance_after)"
                    " VALUES ($1, 'withdraw_refund', $2, $3)",
                    int(row["user_id"]), refund, int(new_bal),
                )
                out["refunded_balance"] = int(new_bal)
            return out


async def top_players(limit: int = 10) -> list[dict]:
    """Richest users by balance, for the panel's «برترین‌ها» screen."""
    async with pool().acquire() as conn:
        rows = await conn.fetch(
            "SELECT telegram_id, username, first_name, balance FROM users"
            " ORDER BY balance DESC LIMIT $1",
            limit,
        )
        return [dict(r) for r in rows]


# --- leaderboard (Saeed, 2026-12-11 ~23:41 Tehran) -----------------------
# Trigger «لیدربرد» (bare — he first said «لیدربرد میویی», then
# corrected it to bare «لیدربرد» at ~23:47). Four categories, all
# top-10 by a different number:
#   شکارچی‌های برد — most wins (count of 'win' credits)
#   پرقمارترین‌ها — most games played (table_players rows)
#   میولدارها — richest by balance (top_players() above)
#   دل‌گنده‌ها — biggest bettors: largest TOTAL entry volume
#     wagered (sum of -amount on 'entry' rows), NOT the biggest
#     single bet — that is the «دل‌گنده» reading Saeed's panel
#     implies (the one who stakes the most overall).

async def leaderboard_winners(limit: int = 10) -> list[dict]:
    """Top winners by win COUNT (Saeed 2026-12-17, msg 2070);
    total_won kept as tie-break / info."""
    async with pool().acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT u.telegram_id, u.username, u.first_name,
                   COALESCE(SUM(t.amount), 0) AS total_won,
                   COUNT(*) AS wins
            FROM users u
            JOIN transactions t ON t.user_id = u.telegram_id AND t.kind = 'win'
            GROUP BY u.telegram_id, u.username, u.first_name
            ORDER BY wins DESC, total_won DESC LIMIT $1
            """,
            limit,
        )
        return [dict(r) for r in rows]


async def leaderboard_games(limit: int = 10) -> list[dict]:
    """Most games played (table_players rows per user)."""
    async with pool().acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT u.telegram_id, u.username, u.first_name,
                   COUNT(*) AS games
            FROM users u
            JOIN table_players p ON p.user_id = u.telegram_id
            GROUP BY u.telegram_id, u.username, u.first_name
            ORDER BY games DESC LIMIT $1
            """,
            limit,
        )
        return [dict(r) for r in rows]


async def leaderboard_whales(limit: int = 10) -> list[dict]:
    """Biggest bettors by TOTAL entry volume wagered (sum of the
    entry amounts they staked across all tables)."""
    async with pool().acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT u.telegram_id, u.username, u.first_name,
                   COALESCE(SUM(-t.amount), 0) AS volume,
                   COUNT(*) AS entries
            FROM users u
            JOIN transactions t ON t.user_id = u.telegram_id AND t.kind = 'entry'
            GROUP BY u.telegram_id, u.username, u.first_name
            ORDER BY volume DESC LIMIT $1
            """,
            limit,
        )
        return [dict(r) for r in rows]


# Saeed, 2026-12-17 (msg 2067): reference leaderboard ends with the
# viewer's own «رتبه شما : N (مقدار)» line. Rank = 1 + how many
# players are strictly ahead (ties share a rank). {} = not ranked
# in that category yet (no wins / games / entries, or unknown user).
_LB_RANK_SQL = {
    "wins": """
        WITH agg AS (
            SELECT user_id, COUNT(*) AS v FROM transactions
            WHERE kind = 'win' GROUP BY user_id)
        SELECT v AS value,
               (SELECT COUNT(*) + 1 FROM agg a2 WHERE a2.v > agg.v) AS rank
        FROM agg WHERE user_id = $1""",
    "games": """
        WITH agg AS (
            SELECT user_id, COUNT(*) AS v FROM table_players
            GROUP BY user_id)
        SELECT v AS value,
               (SELECT COUNT(*) + 1 FROM agg a2 WHERE a2.v > agg.v) AS rank
        FROM agg WHERE user_id = $1""",
    "rich": """
        SELECT balance AS value,
               (SELECT COUNT(*) + 1 FROM users u2
                WHERE u2.balance > users.balance) AS rank
        FROM users WHERE telegram_id = $1""",
    "whales": """
        WITH agg AS (
            SELECT user_id, SUM(-amount) AS v FROM transactions
            WHERE kind = 'entry' GROUP BY user_id)
        SELECT v AS value,
               (SELECT COUNT(*) + 1 FROM agg a2 WHERE a2.v > agg.v) AS rank
        FROM agg WHERE user_id = $1""",
}


async def leaderboard_rank(category: str, telegram_id: int) -> dict:
    """{'rank': int, 'value': int} for one player, or {} if unranked."""
    sql = _LB_RANK_SQL.get(category)
    if sql is None:
        return {}
    async with pool().acquire() as conn:
        row = await conn.fetchrow(sql, int(telegram_id))
    if row is None:
        return {}
    return {"rank": int(row["rank"]), "value": int(row["value"])}


async def recent_games(limit: int = 10) -> list[dict]:
    """Last finished tables with their top scorer (the winner, or the
    top scorer of a tied/refunded table) — for «بازی‌های اخیر»."""
    async with pool().acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT t.id, t.mode, t.entry_amount, t.prize, t.status,
                   t.created_at,
                   w.user_id AS winner_id,
                   u.first_name AS winner_name, u.username AS winner_username
            FROM tables t
            LEFT JOIN LATERAL (
                SELECT user_id FROM table_players WHERE table_id = t.id
                ORDER BY total_score DESC LIMIT 1
            ) w ON true
            LEFT JOIN users u ON u.telegram_id = w.user_id
            WHERE t.status = 'finished'
            ORDER BY t.created_at DESC LIMIT $1
            """,
            limit,
        )
        return [dict(r) for r in rows]


async def user_stats(telegram_id: int) -> dict | None:
    """One player's full picture for the panel's user lookup:
    balance, games played, entry volume, withdrawals, banned flag.
    Returns None when the user has never touched the bot."""
    async with pool().acquire() as conn:
        user = await conn.fetchrow(
            "SELECT telegram_id, username, first_name, balance, bank_account,"
            " created_at FROM users WHERE telegram_id = $1",
            telegram_id,
        )
        if user is None:
            return None
        games = await conn.fetchval(
            "SELECT count(*) FROM table_players WHERE user_id = $1", telegram_id)
        volume = await conn.fetchval(
            "SELECT COALESCE(SUM(-amount), 0) FROM transactions"
            " WHERE user_id = $1 AND kind = 'entry'",
            telegram_id)
        wd = await conn.fetchrow(
            "SELECT count(*) AS n, COALESCE(SUM(-amount), 0) AS total"
            " FROM transactions WHERE user_id = $1 AND kind = 'withdraw'",
            telegram_id)
        banned = await conn.fetchrow(
            "SELECT 1 FROM banned_users WHERE telegram_id = $1", telegram_id)
        return {
            "user": dict(user),
            "games": int(games),
            "entry_volume": int(volume),
            "withdrawals": int(wd["n"]),
            "withdrawn_total": int(wd["total"]),
            "banned": banned is not None,
        }


async def all_user_ids() -> list[int]:
    """Every user who ever touched the bot — the broadcast audience."""
    async with pool().acquire() as conn:
        rows = await conn.fetch("SELECT telegram_id FROM users")
        return [int(r["telegram_id"]) for r in rows]


# --- bans --------------------------------------------------------------------

async def is_banned(telegram_id: int) -> bool:
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            "SELECT 1 FROM banned_users WHERE telegram_id = $1", telegram_id
        )
        return row is not None


async def ban_user(telegram_id: int, banned_by: int, reason: str | None) -> bool:
    """Ban a user. Returns False if already banned."""
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO banned_users (telegram_id, reason, banned_by)"
            " VALUES ($1, $2, $3)"
            " ON CONFLICT (telegram_id) DO NOTHING RETURNING telegram_id",
            telegram_id, reason, banned_by,
        )
        return row is not None


async def unban_user(telegram_id: int) -> bool:
    """Unban a user. Returns False if they were not banned."""
    async with pool().acquire() as conn:
        result = await conn.execute(
            "DELETE FROM banned_users WHERE telegram_id = $1", telegram_id
        )
        return result != "DELETE 0"


async def list_banned() -> list[dict]:
    async with pool().acquire() as conn:
        rows = await conn.fetch(
            "SELECT telegram_id, reason, banned_by, banned_at"
            " FROM banned_users ORDER BY banned_at"
        )
        return [dict(r) for r in rows]


# --- profile / history / tickets (Saeed, 2026-12-12 ~09:31) ----------------

async def set_player_score(table_id: str, user_id: int, score: int,
                           result: dict) -> bool:
    """Store a mini-game result on a player row (rounds = [result]).

    Once only: the UPDATE is guarded by ``rounds = '[]'`` so a
    second throw (or two racing dice messages) can never overwrite
    the first score — a player cannot re-throw until he likes the
    result. Returns True when this call recorded the score."""
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE table_players SET rounds = $3::jsonb, total_score = $4"
            " WHERE table_id = $1 AND user_id = $2"
            " AND rounds = '[]'::jsonb"
            " AND EXISTS (SELECT 1 FROM tables t WHERE t.id = $1"
            "             AND t.status = 'playing')"
            " RETURNING user_id",
            UUID(table_id), user_id, json.dumps([result]), int(score),
        )
        return row is not None


async def profile_stats(telegram_id: int) -> dict | None:
    """Personal profile: balance, rank, games W/L, wagered/won,
    biggest win, deposits, withdrawals, transfers in/out."""
    async with pool().acquire() as conn:
        user = await conn.fetchrow(
            "SELECT telegram_id, username, first_name, balance, bank_account,"
            " created_at FROM users WHERE telegram_id = $1", telegram_id)
        if user is None:
            return None
        rank = await conn.fetchval(
            "SELECT count(*) + 1 FROM users WHERE balance > $1",
            int(user["balance"]))
        agg = await conn.fetchrow(
            """
            SELECT
              COALESCE(SUM(-amount) FILTER (WHERE kind='entry'),0) AS wagered,
              COALESCE(SUM(amount) FILTER (WHERE kind='win'),0) AS won,
              COALESCE(MAX(amount) FILTER (WHERE kind='win'),0) AS biggest_win,
              count(*) FILTER (WHERE kind='win') AS wins,
              COALESCE(SUM(amount) FILTER (WHERE kind IN
                  ('deposit','bank_deposit','charge')),0) AS deposits,
              count(*) FILTER (WHERE kind IN
                  ('deposit','bank_deposit','charge')) AS deposit_count,
              COALESCE(SUM(-amount) FILTER (WHERE kind='withdraw'),0) AS withdrawn,
              count(*) FILTER (WHERE kind='withdraw') AS withdraw_count,
              COALESCE(SUM(-amount) FILTER (WHERE kind='transfer_out'),0) AS sent,
              COALESCE(SUM(amount) FILTER (WHERE kind='transfer_in'),0) AS received
            FROM transactions WHERE user_id = $1
            """, telegram_id)
        games = await conn.fetchrow(
            """
            SELECT count(*) AS played,
                   count(*) FILTER (WHERE t.status='finished') AS finished,
                   count(*) FILTER (WHERE t.status='finished' AND NOT EXISTS
                       (SELECT 1 FROM transactions x WHERE x.user_id=p.user_id
                        AND x.table_id=t.id AND x.kind IN ('win','refund')))
                       AS losses
            FROM table_players p JOIN tables t ON t.id = p.table_id
            WHERE p.user_id = $1
            """, telegram_id)
        per_game = await conn.fetch(
            """
            SELECT COALESCE(t.game,'wheel') AS game,
                   count(*) AS played,
                   count(*) FILTER (WHERE EXISTS
                       (SELECT 1 FROM transactions x
                        WHERE x.user_id=p.user_id AND x.table_id=t.id
                          AND x.kind='win')) AS wins
            FROM table_players p JOIN tables t ON t.id = p.table_id
            WHERE p.user_id = $1 AND t.status='finished'
            GROUP BY COALESCE(t.game,'wheel')
            """, telegram_id)
        out = dict(user); out.update({k: int(v) for k, v in dict(agg).items()})
        out["per_game"] = {r["game"]: (int(r["played"]), int(r["wins"]))
                           for r in per_game}
        out.update({k: int(v) for k, v in dict(games).items()})
        out["rank"] = int(rank)
        return out


async def user_history(telegram_id: int, bank_only: bool = False,
                       limit: int = 15) -> list[dict]:
    """Latest ledger rows; bank_only = deposits/withdrawals only."""
    kinds = ("deposit", "bank_deposit", "charge", "withdraw", "withdraw_refund")
    async with pool().acquire() as conn:
        if bank_only:
            rows = await conn.fetch(
                "SELECT kind, amount, balance_after, created_at, withdraw_no,"
                " review_status FROM transactions WHERE user_id=$1"
                " AND kind = ANY($2) ORDER BY created_at DESC, id DESC LIMIT $3",
                telegram_id, list(kinds), limit)
        else:
            rows = await conn.fetch(
                "SELECT kind, amount, balance_after, created_at, withdraw_no,"
                " review_status FROM transactions WHERE user_id=$1"
                " ORDER BY created_at DESC, id DESC LIMIT $2",
                telegram_id, limit)
        return [dict(r) for r in rows]


async def create_ticket(user_id: int, message: str) -> int:
    async with pool().acquire() as conn:
        return int(await conn.fetchval(
            "INSERT INTO support_tickets (user_id, message) VALUES ($1,$2)"
            " RETURNING id", user_id, message))


async def open_tickets(limit: int = 10) -> list[dict]:
    async with pool().acquire() as conn:
        rows = await conn.fetch(
            "SELECT t.id, t.user_id, t.message, t.created_at,"
            " u.first_name, u.username FROM support_tickets t"
            " JOIN users u ON u.telegram_id=t.user_id"
            " WHERE t.status='open' ORDER BY t.created_at LIMIT $1", limit)
        return [dict(r) for r in rows]


async def answer_ticket(ticket_id: int, admin_id: int, reply: str) -> dict | None:
    """Answer an open ticket once (guarded flip); None if already handled."""
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE support_tickets SET status='answered', admin_reply=$3,"
            " answered_by=$2, answered_at=now()"
            " WHERE id=$1 AND status='open' RETURNING id, user_id", 
            ticket_id, admin_id, reply)
        return dict(row) if row else None


async def close_ticket(ticket_id: int, admin_id: int) -> dict | None:
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE support_tickets SET status='closed', answered_by=$2,"
            " answered_at=now() WHERE id=$1 AND status='open'"
            " RETURNING id, user_id", ticket_id, admin_id)
        return dict(row) if row else None


async def daily_report() -> dict:
    """Today's (Asia/Tehran) money sums for the owner daily report."""
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT
              COALESCE(SUM(amount) FILTER (WHERE kind IN
                  ('deposit','bank_deposit','charge')),0) AS deposits,
              count(*) FILTER (WHERE kind IN
                  ('deposit','bank_deposit','charge')) AS deposit_count,
              COALESCE(SUM(-amount) FILTER (WHERE kind='withdraw'),0)
                  AS withdrawn,
              count(*) FILTER (WHERE kind='withdraw') AS withdraw_count,
              COALESCE(SUM(amount) FILTER (WHERE kind='commission'),0)
                  AS commission,
              COALESCE(SUM(amount) FILTER (WHERE kind IN
                  ('transfer_fee_income','withdraw_fee_income')),0)
                  AS fees,
              COALESCE(SUM(-amount) FILTER (WHERE kind='entry'),0)
                  AS wagered,
              count(DISTINCT table_id) FILTER (WHERE kind='entry')
                  AS tables
            FROM transactions
            WHERE (created_at AT TIME ZONE 'Asia/Tehran')::date
                  = (now() AT TIME ZONE 'Asia/Tehran')::date
            """)
        return {k: int(v) for k, v in dict(row).items()}
