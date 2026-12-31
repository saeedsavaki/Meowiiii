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
import time
from datetime import time as dt_time, timezone

from telegram import Update
from telegram.ext import (
    Application,
    ApplicationHandlerStop,
    CallbackQueryHandler,
    ChatMemberHandler,
    CommandHandler,
    MessageHandler,
    TypeHandler,
    filters,
)

from . import backup, db, handlers, logguard, redis_client as rds, services
from .config import fmt, settings
from .premium import premium_entities as _ents

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO
)
log = logging.getLogger("meowie-bot-casino")


async def expire_tables(context) -> None:
    """JobQueue task, every 10s: settle tables past their TTL.

    Open / nobody threw: refund everyone (2026-12-14). Playing with
    throwers and non-throwers: non-throwers forfeit, winner among
    throwers takes 90% of the pot (Saeed, 2026-12-18 msg 2467).
    Settlement is one atomic transaction (db.settle_expired_table_
    atomic); the result edits the SAME table panel."""
    for table in await db.expired_tables():
        settled = await db.settle_expired_table_atomic(table["id"])
        if settled is None:
            continue  # a concurrent caller already settled it
        if settled["outcome"] == "forfeit":
            players = settled["players"]
            names = await services._names(
                [int(p["user_id"]) for p in players])
            forfeiters = " و ".join(
                names.get(uid, str(uid))
                for uid in settled["forfeiter_ids"])
            text = services.result_text(
                table, players, names, settled["winner_ids"],
                settled["amount_each"], settled["commission"],
                note=(f"⏰ مهلت تموم شد و {forfeiters} پرتاب نکرد؛ "
                      "ورودیش سوخت و برنده از بین پرتاب‌کننده‌ها "
                      "مشخص شد."))
        else:
            text = "⏰ مهلت این میز تموم شد، میز بسته شد و ورودی همه برگشت."
        try:
            await context.bot.edit_message_text(
                chat_id=table["chat_id"],
                message_id=table["table_message_id"],
                text=text, entities=handlers._ents(text))
        except Exception:
            pass
        log.info("expired table %s, %s", table["id"], settled["outcome"])


async def dedupe_update(update: Update, context) -> None:
    """Drop a redelivered update (webhook retry / polling overlap).

    Money commands (انتقال, قمار <amount>, برداشت reply) are not
    naturally idempotent, so the same update_id must never run
    twice. Redis SET NX with a 1h TTL is the guard; if Redis is
    unreachable we fail OPEN (log only) rather than stopping the bot.
    """
    try:
        fresh = await rds.get_redis().set(
            f"seen_update:{update.update_id}", "1", nx=True, ex=3600)
    except Exception:
        log.exception("update dedupe check failed; processing anyway")
        return
    if not fresh:
        log.info("duplicate update %s ignored", update.update_id)
        raise ApplicationHandlerStop


async def on_error(update, context) -> None:
    """Never leave a throw silent (Saeed 2026-12-18 «اسلات ریپ
    میزنیم روشون ولی جواب نمیده»): log every handler error, and if
    it was a dice throw, tell the player it did not count so they
    can throw again instead of the table looking stuck."""
    log.exception("handler error", exc_info=context.error)
    try:
        msg = getattr(update, "message", None)
        if msg is not None and getattr(msg, "dice", None) is not None:
            text = ("⚠️ پرتابت ثبت نشد، یه خطای داخلی پیش اومد؛ "
                    "دوباره روی پنل میز ریپلای کن و بفرست.")
            await msg.reply_text(text, entities=_ents(text))
    except Exception:
        pass


async def health_job(context) -> None:
    """Internal healthcheck every 60s: Postgres + Redis ping.

    Polling mode (Railway, WEBHOOK_URL empty) has no HTTP port, so
    a platform HTTP healthcheck cannot work there — this job is the
    health signal instead; failures are logged loudly for Railway
    logs. It never raises (a failed ping must not kill the job)."""
    try:
        async with db.pool().acquire() as conn:
            await conn.fetchval("SELECT 1")
        await rds.get_redis().ping()
    except Exception:
        log.exception("HEALTHCHECK FAILED: Postgres/Redis unreachable")


# Telegram bots can send documents up to 50 MB.
BACKUP_TELEGRAM_LIMIT = 50 * 1024 * 1024


async def backup_job(context) -> None:
    """Daily logical DB backup (app/backup.py) + auto-send the file
    to the owner's Telegram private chat ONLY (Saeed, 2026-12-14:
    «آره خودکار بفرسته تلگرام اطلاعات پاک بشه بگا میرم») so it
    survives the host being wiped. Never sent to the group or to
    admins — the dump holds every player's balance/account number.
    Failure only logs + warns the owner and never deletes the local
    backup — a failed backup must never take the bot down."""
    try:
        path = await backup.run_backup()
        if path is None or not settings.backup_send_to_telegram:
            return
        # Redeploys restart the job (first run 5 min after boot), so
        # a night of pushes used to spam the owner's PV with a backup
        # per deploy. Send at most once per backup interval, tracked
        # in the DB so restarts cannot reset it (Saeed, 2026-12-15).
        last = await db.get_setting("last_backup_sent_at")
        if last and time.time() - float(last) < \
                settings.backup_send_interval_hours * 3600:
            log.info("db backup kept local; telegram send skipped "
                     "(last sent %.1fh ago)",
                     (time.time() - float(last)) / 3600)
            return
        size = path.stat().st_size
        if size > BACKUP_TELEGRAM_LIMIT:
            log.warning("db backup too large for telegram: %s (%d bytes)",
                        path, size)
            await context.bot.send_message(
                chat_id=settings.owner_id,
                text=("⚠️ بکاپ خودکار دیتابیس کازینو گرفته شد ولی حجمش "
                      f"({size // (1024 * 1024)} مگابایت) از سقف ارسال "
                      "تلگرام (50 مگابایت) بیشتره و فرستاده نشد.\n"
                      f"🗂 {path.name} روی هاست هست؛ دستی برش دار."), entities=_ents("⚠️ بکاپ خودکار دیتابیس کازینو گرفته شد ولی حجمش "
                      f"({size // (1024 * 1024)} مگابایت) از سقف ارسال "
                      "تلگرام (50 مگابایت) بیشتره و فرستاده نشد.\n"
                      f"🗂 {path.name} روی هاست هست؛ دستی برش دار."))
            return
        with open(path, "rb") as fh:
            await context.bot.send_document(
                chat_id=settings.owner_id, document=fh,
                filename=path.name,
                caption=("📦 بکاپ خودکار دیتابیس کازینو\n"
                         f"🗂 {path.name}\n"
                         f"📦 حجم: {max(size // 1024, 1):,} کیلوبایت\n"
                         "این فایل رو نگه دار؛ اگه هاست/دیتابیس پاک شد، "
                         "اطلاعات از همین فایل برمی‌گرده."), caption_entities=_ents("📦 بکاپ خودکار دیتابیس کازینو\n"
                         f"🗂 {path.name}\n"
                         f"📦 حجم: {max(size // 1024, 1):,} کیلوبایت\n"
                         "این فایل رو نگه دار؛ اگه هاست/دیتابیس پاک شد، "
                         "اطلاعات از همین فایل برمی‌گرده."))
        await db.set_setting("last_backup_sent_at", str(time.time()))
        log.info("db backup sent to owner telegram: %s", path)
    except Exception:
        log.exception("db backup failed")
        try:
            await context.bot.send_message(
                chat_id=settings.owner_id,
                text="⚠️ بکاپ خودکار دیتابیس کازینو ناموفق بود! لاگ ربات رو چک کن.", entities=_ents("⚠️ بکاپ خودکار دیتابیس کازینو ناموفق بود! لاگ ربات رو چک کن."))
        except Exception:
            pass



async def daily_report_job(context) -> None:
    """گزارش روزانه ادمین (Saeed, 2026-12-14): today's deposits /
    withdrawals / commission / fees to the owner PV only."""
    try:
        r = await db.daily_report()
        text = ("📊 گزارش روزانه کازینو میویی\n"
                "➖➖➖➖➖➖➖➖➖➖\n"
                f"💰 واریز: {fmt(r['deposits'])} ({r['deposit_count']} بار)\n"
                f"💸 برداشت: {fmt(r['withdrawn'])} ({r['withdraw_count']} بار)\n"
                f"🎰 مجموع شرط‌ها: {fmt(r['wagered'])} روی {r['tables']} میز\n"
                f"💼 کمیسیون میزها: {fmt(r['commission'])}\n"
                f"🧾 کارمزدها: {fmt(r['fees'])}")
        await context.bot.send_message(
            chat_id=settings.owner_id, text=text, entities=_ents(text))
    except Exception:
        log.exception("daily report failed")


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
    # Seeing the Meowie bank panel (Saeed 2026-12-31): an ordinary
    # bot message in a group reaches this bot only with Bot-to-Bot
    # Communication Mode AND (admin rights OR privacy mode off).
    # can_communicate_with_bots alone was not enough — the panel
    # owner mapping stayed empty after deploy. setMySettings
    # (Bot API 10.5) can set both: can_read_all_group_messages
    # disables privacy mode. Best-effort: failure only logs;
    # BotFather / making the bot admin also fixes it, and the
    # panel-name fallback in register_account_cmd covers the rest.
    try:
        await app.bot.do_api_request(
            "setMySettings",
            api_kwargs={"can_communicate_with_bots": True,
                        "can_read_all_group_messages": True})
        log.info("Bot-to-Bot Communication Mode + privacy off")
    except Exception:
        log.exception(
            "setMySettings failed; enable Bot-to-Bot Communication "
            "Mode and turn privacy mode off in BotFather, or make "
            "the bot a group admin")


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
    # Dedupe first (group -1 runs before every other handler).
    app.add_error_handler(on_error)
    app.add_handler(TypeHandler(Update, dedupe_update), group=-1)
    app.add_handler(CommandHandler("start", handlers.start))
    app.add_handler(CommandHandler("help", handlers.help_cmd))
    app.add_handler(CommandHandler("admin", handlers.admin_cmd))
    app.add_handler(CallbackQueryHandler(handlers.on_callback))
    # THE spin: a 🎰 slot-machine dice message replying to a table
    # message (🎲/🎳/🏀/🎯 for the mini-game duels). Registered BEFORE
    # the text router; dice messages have no text anyway.
    # Dice.ALL, not the per-emoji filters: every dice throw must
    # reach on_slot_dice, which checks the emoji itself and never
    # leaves a throw silent (Saeed 2026-12-20: slot throws spun
    # but no score was recorded and the bot said nothing, while
    # the other games worked).
    app.add_handler(MessageHandler(
        filters.Dice.ALL, handlers.on_slot_dice))
    # A slot STICKER is not a dice roll (no dice.value); warn
    # instead of silence when it replies to a table panel.
    app.add_handler(MessageHandler(
        filters.Sticker.ALL, handlers.on_slot_sticker))
    # Plain-text router handles موجودی / قمار / کازینو
    # and replies to the setup panel. Commands are excluded.
    # Welcome new group members (text set in the admin panel).
    app.add_handler(MessageHandler(
        filters.StatusUpdate.NEW_CHAT_MEMBERS, handlers.on_new_members))
    # Joining via invite/public link may not create a service
    # message; chat_member updates (bot is admin, allowed_updates
    # is ALL_TYPES) are the reliable join signal (2026-12-15).
    app.add_handler(ChatMemberHandler(
        handlers.on_chat_member, ChatMemberHandler.CHAT_MEMBER))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handlers.on_text))
    # Meowie edits its panel into the successful receipt — without
    # this, instant auto-charge never sees the receipt.
    app.add_handler(MessageHandler(
        filters.UpdateType.EDITED_MESSAGE & filters.TEXT, handlers.on_text))
    app.job_queue.run_repeating(expire_tables, interval=10, first=10)
    app.job_queue.run_repeating(health_job, interval=60, first=30)
    # Daily owner report 23:30 Tehran = 20:00 UTC.
    app.job_queue.run_daily(
        daily_report_job, time=dt_time(20, 0, tzinfo=timezone.utc))
    # Log guardian (Saeed, 2026-12-11): auto-delete old logs every 6h.
    app.job_queue.run_repeating(
        cleanup_logs_job, interval=6 * 3600, first=3600)
    # Daily DB backup (first run 5 min after boot, then every
    # BACKUP_INTERVAL_HOURS), auto-sent to the owner's Telegram.
    # BACKUP_DIR empty AND BACKUP_SEND_TO_TELEGRAM=0 disables it.
    if settings.backup_dir or settings.backup_send_to_telegram:
        app.job_queue.run_repeating(
            backup_job,
            interval=min(settings.backup_interval_hours,
                         settings.backup_send_interval_hours) * 3600,
            first=300)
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
