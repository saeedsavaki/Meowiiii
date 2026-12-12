"""Redis: setup-draft state + per-user / per-table distributed locks.

The setup draft is the exact state the reference bot shows while a table
is being configured (amount "درحال تعیین", player count "درحال تعیین").
It lives in Redis with the same 300s TTL as a table, so a half-finished
setup disappears on its own.
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Optional

import redis.asyncio as redis

from .config import settings

_client: Optional[redis.Redis] = None


def get_redis() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.from_url(settings.redis_url, decode_responses=True)
    return _client


async def close_redis() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


@asynccontextmanager
async def user_lock(user_id: int, timeout: int = 10) -> AsyncIterator[bool]:
    """Serialize all money/table actions for one user (prevents double-spend
    when the same user taps Join twice, or sends two `قمار` messages)."""
    client = get_redis()
    lock = client.lock(f"lock:user:{user_id}", timeout=timeout, blocking_timeout=5)
    acquired = await lock.acquire()
    try:
        yield acquired
    finally:
        if acquired:
            try:
                await lock.release()
            except Exception:
                pass


# --- setup draft -------------------------------------------------------------

def _setup_key(chat_id: int, user_id: int) -> str:
    return f"setup:{chat_id}:{user_id}"


async def get_setup(chat_id: int, user_id: int) -> dict | None:
    raw = await get_redis().get(_setup_key(chat_id, user_id))
    return json.loads(raw) if raw else None


async def save_setup(chat_id: int, user_id: int, draft: dict) -> None:
    await get_redis().set(
        _setup_key(chat_id, user_id), json.dumps(draft),
        ex=settings.table_ttl_seconds,
    )


async def clear_setup(chat_id: int, user_id: int) -> None:
    await get_redis().delete(_setup_key(chat_id, user_id))


async def set_awaiting(chat_id: int, user_id: int, field: str) -> dict | None:
    draft = await get_setup(chat_id, user_id) or {
        "entry": None, "mode": None, "panel_message_id": None, "awaiting": None,
    }
    draft["awaiting"] = field
    await save_setup(chat_id, user_id, draft)
    return draft
