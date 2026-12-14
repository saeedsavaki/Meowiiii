"""Daily logical DB backup (2026-12-14).

The bot image has no pg_dump (python:3.12-slim on Railway), so the
backup is a gzipped JSON dump of every table, taken through the
same asyncpg pool. It is a data safety net — balances, tables,
players, ledger, deposit claims, admins, settings, tickets, bans —
not a byte-level Postgres clone; restore = re-insert the rows
(README §بکاپ). Old backups beyond BACKUP_KEEP are deleted, and
only files named meowie-backup-*.json.gz in BACKUP_DIR are touched.
"""
from __future__ import annotations

import gzip
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from . import db
from .config import settings

log = logging.getLogger("meowie-bot-casino")

TABLES = ("users", "tables", "table_players", "transactions",
          "deposit_claims", "admins", "bot_settings",
          "support_tickets", "banned_users")


def _jsonable(value):
    if isinstance(value, (datetime,)):
        return value.isoformat()
    return str(value) if value is not None and not isinstance(
        value, (int, float, bool, str)) else value


async def run_backup() -> Path | None:
    """Dump all tables to BACKUP_DIR/meowie-backup-<UTC>.json.gz."""
    # Even with BACKUP_DIR empty, still write to ./backups when the
    # Telegram auto-send is on — the file has to exist to be sent.
    out_dir = Path(settings.backup_dir or "backups")
    out_dir.mkdir(parents=True, exist_ok=True)
    data: dict[str, list[dict]] = {}
    async with db.pool().acquire() as conn:
        # One repeatable-read snapshot: balances and ledger rows in
        # the dump always agree with each other, even while games
        # are running during the backup.
        async with conn.transaction(isolation="repeatable_read",
                                    readonly=True):
            for table in TABLES:
                rows = await conn.fetch(f"SELECT * FROM {table}")
                data[table] = [{k: _jsonable(v) for k, v in dict(r).items()}
                               for r in rows]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = out_dir / f"meowie-backup-{stamp}.json.gz"
    payload = json.dumps(
        {"created_at": datetime.now(timezone.utc).isoformat(),
         "tables": data}, ensure_ascii=False).encode()
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wb") as fh:
        fh.write(payload)
    tmp.replace(path)  # atomic: a crash never leaves a half backup
    # Retention: keep the newest BACKUP_KEEP, delete only our files.
    backups = sorted(out_dir.glob("meowie-backup-*.json.gz"))
    for old in backups[:-settings.backup_keep] if settings.backup_keep > 0 else []:
        old.unlink(missing_ok=True)
    log.info("db backup written: %s (%d tables)", path, len(data))
    return path
