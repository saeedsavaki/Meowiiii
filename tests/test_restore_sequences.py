"""Restore sequence-reset tests (2026-12-15).

A real backup->restore round-trip on a throwaway Postgres showed
every table and balance came back, but the first withdrawal after
the restore would reuse number #1: withdraw_no comes from the
standalone withdraw_no_seq sequence, which restore never reset.
Offline mock only: no DB, no Telegram.
"""
import gzip
import importlib.util
import json
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

HAS_DEPS = all(importlib.util.find_spec(m) for m in ("asyncpg", "dotenv"))


@unittest.skipUnless(HAS_DEPS, "asyncpg/dotenv not installed")
class RestoreResetsWithdrawSequence(unittest.IsolatedAsyncioTestCase):
    async def test_withdraw_no_seq_reset_after_restore(self):
        from app import restore

        executed = []

        class FakeConn:
            def transaction(self):
                @asynccontextmanager
                async def _tx():
                    yield
                return _tx()

            async def fetch(self, *args):
                return []

            async def execute(self, sql, *args):
                executed.append(sql)
                return "INSERT 0 1"

            async def close(self):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "meowie-backup-20261215-000000.json.gz"
            with gzip.open(path, "wt", encoding="utf-8") as fh:
                json.dump({"tables": {}}, fh)
            with patch("asyncpg.connect",
                       new=AsyncMock(return_value=FakeConn())):
                await restore.restore(path)

        self.assertTrue(
            any("setval('withdraw_no_seq'" in sql
                and "MAX(withdraw_no)" in sql for sql in executed),
            f"withdraw_no_seq never reset; executed={executed}")
