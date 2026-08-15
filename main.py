from __future__ import annotations

import asyncio
import logging
import sys
from logging.handlers import RotatingFileHandler

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from bot.handlers import admin, common, session_flow, windows
from bot.messages import msg
from core import matchmaker, orchestrator, timeouts
from core.config_matrix import init_matrix_if_empty
from settings import LOGS_DIR, ensure_dirs, settings
from storage.json_store import store
from storage.models import SessionStatus


def setup_logging() -> None:
    ensure_dirs()
    handler = RotatingFileHandler(
        LOGS_DIR / "app.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8"
    )
    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s] %(levelname)-7s %(name)s: %(message)s",
        handlers=[handler, logging.StreamHandler(sys.stdout)],
    )
    logging.getLogger("aiogram").setLevel(logging.WARNING)
    logging.getLogger("apscheduler").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)


log = logging.getLogger(__name__)


async def on_startup(bot: Bot) -> None:
    cells = init_matrix_if_empty()
    log.info("Matrix loaded: %s cells", len(cells))

    timeouts.restore_windows()

    notified = 0
    for session in store.active_sessions():
        if session.status == SessionStatus.RUNNING:
            session.status = SessionStatus.PAUSED
            store.save_session(session)
        for uid in session.human_user_ids():
            try:
                await bot.send_message(uid, msg("SERVER_STARTED"))
                notified += 1
            except Exception:
                log.warning("Failed to notify %s on startup", uid)

    log.info("Startup complete, notified %s users", notified)


async def on_shutdown(bot: Bot) -> None:
    for session in store.active_sessions():
        await orchestrator.pause_session(session.session_id)
        for uid in session.human_user_ids():
            try:
                await bot.send_message(uid, msg("SERVER_SHUTDOWN"))
            except Exception:
                log.warning("Failed to notify %s on shutdown", uid)
    log.info("Shutdown complete")


async def main() -> None:
    setup_logging()

    if not settings.bot_token:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set. Copy .env.example to .env")
    if not settings.admin_ids:
        log.warning("ADMIN_USER_IDS is empty, admin commands will be unavailable")

    bot = Bot(token=settings.bot_token, default=DefaultBotProperties())

    scheduler = AsyncIOScheduler()
    orchestrator.bind_bot(bot)
    matchmaker.bind_bot(bot)
    windows.bind_bot(bot)
    timeouts.bind(bot, scheduler)
    timeouts.register_jobs(scheduler)
    scheduler.start()

    dp = Dispatcher()
    dp.include_router(admin.router)
    dp.include_router(windows.router)
    dp.include_router(common.router)
    dp.include_router(session_flow.router)

    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)

    asyncio.create_task(matchmaker.matchmaker_loop())

    log.info("Bot starting")
    try:
        await dp.start_polling(bot)
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logging.getLogger(__name__).info("Stopped")
