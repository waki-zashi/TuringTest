from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional

from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from bot.messages import msg
from settings import settings
from storage.json_store import store
from storage.models import SessionStatus

log = logging.getLogger(__name__)

_bot: Optional[Bot] = None
_scheduler: Optional[AsyncIOScheduler] = None


def bind(bot: Bot, scheduler: AsyncIOScheduler) -> None:
    global _bot, _scheduler
    _bot = bot
    _scheduler = scheduler


async def remind_before_deadline(user_id: int, timeout_min: int) -> None:
    lead = settings.timeouts.reminder_before_min
    delay = (timeout_min - lead) * 60
    if delay <= 0:
        return
    try:
        await asyncio.sleep(delay)
        await _bot.send_message(user_id, msg("REMINDER", n=lead))
    except asyncio.CancelledError:
        raise
    except Exception:
        log.warning("Reminder failed for %s", user_id)


def spawn_reminder(user_id: Optional[int], timeout_min: int) -> Optional[asyncio.Task]:
    if user_id is None or _bot is None:
        return None
    return asyncio.create_task(remind_before_deadline(user_id, timeout_min))


async def sweep_stale_sessions() -> None:
    from core.orchestrator import fail_session

    cutoff = datetime.utcnow() - timedelta(hours=settings.session.max_age_hours)
    for session in store.active_sessions():
        try:
            created = datetime.fromisoformat(session.created_at.rstrip("Z"))
        except ValueError:
            continue
        if created < cutoff:
            log.info("Sweeping stale session %s", session.session_id)
            await fail_session(session.session_id, "stale_session_sweep")


async def sweep_stale_queue() -> None:
    queue = store.get_queue()
    cutoff = datetime.utcnow() - timedelta(minutes=settings.timeouts.queue_wait_min)
    changed = False

    def fresh(entries):
        nonlocal changed
        kept = []
        for e in entries:
            try:
                joined = datetime.fromisoformat(e.joined_at.rstrip("Z"))
            except ValueError:
                kept.append(e)
                continue
            if joined < cutoff:
                changed = True
            else:
                kept.append(e)
        return kept

    queue.judge_queue = fresh(queue.judge_queue)
    queue.participant_queue = fresh(queue.participant_queue)
    if changed:
        store.save_queue(queue)


def register_jobs(scheduler: AsyncIOScheduler) -> None:
    scheduler.add_job(sweep_stale_sessions, "interval", minutes=15,
                      id="sweep_sessions", replace_existing=True)
    scheduler.add_job(sweep_stale_queue, "interval", minutes=10,
                      id="sweep_queue", replace_existing=True)


def schedule_window(window_id: str, starts_at: datetime) -> None:
    from bot.handlers.windows import fire_window

    _scheduler.add_job(
        fire_window,
        "date",
        run_date=starts_at,
        args=[window_id],
        id=f"window_{window_id}",
        replace_existing=True,
    )
    reminder_at = starts_at - timedelta(minutes=15)
    if reminder_at > datetime.now():
        from bot.handlers.windows import remind_window

        _scheduler.add_job(
            remind_window,
            "date",
            run_date=reminder_at,
            args=[window_id],
            id=f"window_reminder_{window_id}",
            replace_existing=True,
        )


def restore_windows() -> None:
    queue = store.get_queue()
    now = datetime.now()
    for w in queue.scheduled_windows:
        if w.status != "OPEN":
            continue
        try:
            starts = datetime.fromisoformat(w.starts_at)
        except ValueError:
            continue
        if starts > now:
            schedule_window(w.window_id, starts)
