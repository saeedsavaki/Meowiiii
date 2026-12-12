"""Entrypoint: webhook server (production, for 10k members) or polling (local dev).

Webhook is the only sane choice at 10k members: Telegram pushes updates
to us, we never poll, and one process can handle many groups because all
state is in Postgres + Redis (the process itself is stateless, so you can
run 2+ replicas behind the same webhook URL).

Run:
  docker compose up --build          # webhook (needs a public WEBHOOK_URL)
  python -m app.main                 # same, if WEBHOOK_URL is set
  WEBHOOK_URL= python -m app.main    # polling, for local testing
"""
from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    MessageHandler,
    filters,
)

from . import db, handlers, logguard, redis_client as rds, services
from .config import settings

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO
)
log = logging.getLogger("meowie-bot-casino")


async def expire_tables(context) -> None:
    """JobQueue task, every 10s: refund + close tables past their 300s TTL
    that never filled up. This is the «میز فقط 300 ثانیه اعتبار دارد» rule."""
    for table in await db.expired_open_tables():
        await db.refund_table(table["id"])
        try:
            await context.bot.edit_message_text(
                chat_id=table["chat_id"], message_id=table["table_message_id"],
                text="⏰ مهلت این میز تموم شد، میز بسته شد و ورودی همه برگشت.",
            )
        except Exception:
            pass
        log.info("expired table %s, refunded", table["id"])


async def cleanup_logs_job(context) -> None:
    """JobQueue task, every 6h: the log guardian (Saeed, 2026-12-11)
    deletes old rotated logs so the host's disk never fills up."""
    report = logguard.cleanup_logs(
        settings.log_dir, settings.log_retention_days, settings.log_max_total_mb)
    log.info("log cleanup: removed %d files, freed %d bytes, %d files left",
             report["removed"], report["freed_bytes"], report["files_left"])


async def on_startup(app: Application) -> None:
    await db.init_pool()
    await rds.get_redis().ping()
    log.info("Postgres + Redis connected")


async def on_shutdown(app: Application) -> None:
    await db.close_pool()
    await rds.close_redis()


def build_app() -> Application:
    if not settings.bot_token:
        raise SystemExit("BOT_TOKEN is not set — copy .env.example to .env and fill it in.")
    app = (
        Application.builder()
        .token(settings.bot_token)
        .post_init(on_startup)
        .post_shutdown(on_shutdown)
        .build()
    )
    app.add_handler(CommandHandler("start", handlers.start))
    app.add_handler(CommandHandler("help", handlers.help_cmd))
    app.add_handler(CommandHandler("admin", handlers.admin_cmd))
    app.add_handler(CallbackQueryHandler(handlers.on_callback))
    # THE spin: a 🎰 slot-machine dice message replying to a table
    # message (🎲/🎳/🏀/🎯 for the mini-game duels). Registered BEFORE
    # the text router; dice messages have no text anyway.
    app.add_handler(MessageHandler(
        filters.Dice.SLOT_MACHINE | filters.Dice.DICE
        | filters.Dice.BOWLING | filters.Dice.BASKETBALL
        | filters.Dice.DARTS,
        handlers.on_slot_dice))
    # Plain-text router handles موجودی / قمار / کازینو / جایزه روزانه
    # and replies to the setup panel. Commands are excluded.
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handlers.on_text))
    app.job_queue.run_repeating(expire_tables, interval=10, first=10)
    # Log guardian (Saeed, 2026-12-11): auto-delete old logs every 6h.
    app.job_queue.run_repeating(
        cleanup_logs_job, interval=6 * 3600, first=3600)
    # No bank-interest job here: the daily «سود بانکی» lives in the
    # separate Meowie bank bot (../meowie-bank-bot/).
    return app


def main() -> None:
    # File logging first: the guardian rotates logs/bot.log (5 MB x 3)
    # and the 6h job above deletes old rotations.
    logguard.setup_file_logging(settings.log_dir)
    app = build_app()
    if settings.webhook_url:
        url = f"{settings.webhook_url}{settings.webhook_path}"
        log.info("Starting webhook server on %s:%s -> %s", settings.host, settings.port, url)
        app.run_webhook(
            listen=settings.host,
            port=settings.port,
            url_path=settings.webhook_path.strip("/"),
            webhook_url=url,
            secret_token=settings.webhook_secret or None,
            allowed_updates=Update.ALL_TYPES,
        )
    else:
        log.info("No WEBHOOK_URL — starting polling (local dev only)")
        app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
