"""Restore a meowie-backup-*.json.gz into Postgres.

Saeed, 2026-12-15: Railway trial volumes are deleted 30 days after
the trial credits expire, so the daily backup sent to his Telegram
PV must actually be restorable, not just a file. Usage on any host
with the bot code and DATABASE_URL pointing at the NEW database:

    python -m app.restore meowie-backup-YYYYMMDD-HHMMSS.json.gz

Inserts every row in FK order with ON CONFLICT DO NOTHING (safe to
re-run; existing rows win). The schema must already exist — boot
the bot once against the new database first, then restore.
"""
from __future__ import annotations

import asyncio
import gzip
import json
import sys
import uuid
from datetime import date, datetime
from pathlib import Path


TABLES = ("users", "tables", "table_players", "transactions",
          "deposit_claims", "admins", "bot_settings",
          "support_tickets", "banned_users")  # same order as backup.py


def load_backup(path: str | Path) -> dict[str, list[dict]]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        payload = json.load(fh)
    tables = payload.get("tables", payload)
    return {t: tables.get(t, []) for t in TABLES}


def convert(value, data_type: str):
    if value is None:
        return None
    if data_type == "uuid":
        return uuid.UUID(str(value))
    if data_type in ("timestamp with time zone",
                     "timestamp without time zone"):
        return datetime.fromisoformat(str(value))
    if data_type == "date":
        return date.fromisoformat(str(value))
    if data_type == "boolean":
        return bool(value)
    if data_type in ("json", "jsonb") and isinstance(value, str):
        return value
    return value


async def restore(path: str | Path) -> dict[str, int]:
    import asyncpg
    from .config import settings
    data = load_backup(path)
    conn = await asyncpg.connect(settings.database_url)
    inserted: dict[str, int] = {}
    try:
        async with conn.transaction():
            for table in TABLES:
                rows = data[table]
                if not rows:
                    inserted[table] = 0
                    continue
                types = {r["column_name"]: r["data_type"] for r in
                         await conn.fetch(
                             "SELECT column_name, data_type FROM "
                             "information_schema.columns "
                             "WHERE table_name = $1", table)}
                cols = [c for c in rows[0] if c in types]
                marks = ", ".join(f"${i + 1}" for i in range(len(cols)))
                sql = (f"INSERT INTO {table} ({', '.join(cols)}) "
                       f"VALUES ({marks}) ON CONFLICT DO NOTHING")
                count = 0
                for row in rows:
                    status = await conn.execute(
                        sql, *[convert(row.get(c), types[c]) for c in cols])
                    if status.endswith(" 1"):
                        count += 1
                inserted[table] = count
            # Keep serial ids ahead of restored rows.
            for table, col in (("transactions", "id"),
                               ("deposit_claims", "id"),
                               ("support_tickets", "id")):
                await conn.execute(
                    f"SELECT setval(pg_get_serial_sequence('{table}', "
                    f"'{col}'), COALESCE((SELECT MAX({col}) FROM "
                    f"{table}), 1))")
            # Withdrawal numbers come from their own sequence
            # (withdraw_no_seq), not a serial column: without this,
            # the first withdrawal after a restore reuses #1 even
            # when restored rows already carry higher numbers
            # (found in a real backup->restore round-trip test,
            # 2026-12-15).
            await conn.execute(
                "SELECT setval('withdraw_no_seq', COALESCE("
                "(SELECT MAX(withdraw_no) FROM transactions), 1))")
    finally:
        await conn.close()
    return inserted


def main() -> None:
    if len(sys.argv) != 2:
        print(__doc__)
        raise SystemExit(2)
    result = asyncio.run(restore(sys.argv[1]))
    for table, count in result.items():
        print(f"{table}: {count} rows inserted")
    print("restore done")


if __name__ == "__main__":
    main()
