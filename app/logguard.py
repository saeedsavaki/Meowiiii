"""Log guardian («نگهبان لاگ») — keeps the bot's log files from eating
the host's disk.

Saeed, 2026-12-11 ~21:16 Tehran («اینارو الان بساز»): the bot needs a
guardian that automatically deletes old logs so memory/disk never
fills up. This module is stdlib-only so it can be unit-tested without
Postgres/Redis:

* :func:`setup_file_logging` — attach a RotatingFileHandler to the
  root logger (``logs/bot.log``, 5 MB per file, 3 backups) next to
  the existing console handler from ``logging.basicConfig``.
* :func:`cleanup_logs` — delete rotated log files older than
  ``keep_days`` and, if the log dir is still over ``max_total_mb``,
  delete the oldest files first until it fits. Returns a small
  report dict (files removed, bytes freed, bytes left).
* :func:`log_dir_report` — current log-dir size, used by the admin
  panel's «وضعیت هاست» screen.

A JobQueue job in ``app.main`` calls :func:`cleanup_logs` every
6 hours; the admin panel also has a «🧹 پاک‌کردن لاگ‌ها» button
that runs it on demand.
"""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

# Process start, for the admin panel's uptime line. Set at import
# time — the package is imported once when the bot process starts.
PROCESS_STARTED_AT = datetime.now(timezone.utc)

DEFAULT_LOG_DIR = "logs"
DEFAULT_MAX_BYTES = 5 * 1024 * 1024  # 5 MB per file
DEFAULT_BACKUP_COUNT = 3
DEFAULT_KEEP_DAYS = 7
DEFAULT_MAX_TOTAL_MB = 50


def setup_file_logging(log_dir: str = DEFAULT_LOG_DIR,
                       max_bytes: int = DEFAULT_MAX_BYTES,
                       backup_count: int = DEFAULT_BACKUP_COUNT) -> Path:
    """Attach a rotating file handler to the root logger.

    Returns the path of the active log file. Safe to call when the
    directory is not writable: it logs a warning and returns the
    would-be path, leaving console logging untouched.
    """
    from logging.handlers import RotatingFileHandler

    path = Path(log_dir)
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logging.getLogger("meowie-bot-casino").warning(
            "cannot create log dir %s: %s — file logging disabled", path, exc)
        return path / "bot.log"
    log_file = path / "bot.log"
    handler = RotatingFileHandler(
        log_file, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8")
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(handler)
    return log_file


def _log_files(log_dir: Path) -> list[Path]:
    if not log_dir.is_dir():
        return []
    return sorted(
        (p for p in log_dir.iterdir()
         if p.is_file() and p.name.startswith("bot.log")),
        key=lambda p: p.stat().st_mtime,
    )


def log_dir_report(log_dir: str = DEFAULT_LOG_DIR) -> dict:
    """Current log-dir usage: file count + total bytes."""
    files = _log_files(Path(log_dir))
    total = sum(p.stat().st_size for p in files)
    return {"files": len(files), "bytes": total}


def cleanup_logs(log_dir: str = DEFAULT_LOG_DIR,
                 keep_days: int = DEFAULT_KEEP_DAYS,
                 max_total_mb: int = DEFAULT_MAX_TOTAL_MB) -> dict:
    """Delete old / excess log files. Never deletes the active log.

    * Rotated files (``bot.log.1`` …) older than ``keep_days`` go first.
    * If the dir is still over ``max_total_mb``, the oldest rotated
      files go next until it fits (or only the active log is left).

    The active ``bot.log`` itself is only ever truncated by rotation,
    never deleted here — the bot keeps writing to it.
    """
    path = Path(log_dir)
    files = _log_files(path)
    removed, freed = 0, 0
    now = time.time()
    cutoff = now - keep_days * 86400

    def _remove(p: Path) -> None:
        nonlocal removed, freed
        try:
            size = p.stat().st_size
            p.unlink()
            removed += 1
            freed += size
        except OSError:
            pass

    # 1. Rotated logs older than keep_days.
    for p in files:
        if p.name != "bot.log" and p.stat().st_mtime < cutoff:
            _remove(p)

    # 2. Still too big? Drop the oldest rotated files until it fits.
    files = _log_files(path)
    total = sum(p.stat().st_size for p in files)
    limit = max_total_mb * 1024 * 1024
    for p in files:
        if total <= limit:
            break
        if p.name == "bot.log":
            continue
        total -= p.stat().st_size
        _remove(p)

    left = log_dir_report(log_dir)
    return {
        "removed": removed,
        "freed_bytes": freed,
        "files_left": left["files"],
        "bytes_left": left["bytes"],
    }


def format_uptime(since: datetime | None = None) -> str:
    """«3 روز 4 ساعت» style uptime for the admin status screen."""
    start = since or PROCESS_STARTED_AT
    seconds = max(0, int((datetime.now(timezone.utc) - start).total_seconds()))
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    parts = []
    if days:
        parts.append(f"{days} روز")
    if hours:
        parts.append(f"{hours} ساعت")
    if minutes:
        parts.append(f"{minutes} دقیقه")
    if not parts:
        parts.append(f"{seconds} ثانیه")
    return " ".join(parts)


def format_bytes(n: int) -> str:
    """Human-readable byte size (B / KB / MB)."""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:,.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return f"{n} B"
