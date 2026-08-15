from __future__ import annotations

import logging
import uuid
from datetime import datetime

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from bot.keyboards import kb_window_confirm
from core import timeouts
from settings import settings
from storage.json_store import store
from storage.models import ScheduledWindow

log = logging.getLogger(__name__)
router = Router()

_bot = None


def bind_bot(bot) -> None:
    global _bot
    _bot = bot


def _find_window(window_id: str):
    queue = store.get_queue()
    for w in queue.scheduled_windows:
        if w.window_id == window_id:
            return queue, w
    return queue, None


@router.message(Command("window"))
async def cmd_window(message: Message) -> None:
    if message.from_user.id not in settings.admin_ids:
        return

    parts = message.text.split()
    if len(parts) < 3:
        await message.answer(
            "Использование: /window ГГГГ-ММ-ДД ЧЧ:ММ [cell_id ...]\n"
            "Пример: /window 2026-06-10 19:00"
        )
        return

    try:
        starts_at = datetime.strptime(f"{parts[1]} {parts[2]}", "%Y-%m-%d %H:%M")
    except ValueError:
        await message.answer("Не удалось разобрать дату. Формат: 2026-06-10 19:00")
        return

    if starts_at <= datetime.now():
        await message.answer("Это время уже прошло.")
        return

    window = ScheduledWindow(
        window_id=uuid.uuid4().hex[:8],
        starts_at=starts_at.isoformat(),
        target_cells=parts[3:],
    )

    queue = store.get_queue()
    queue.scheduled_windows.append(window)
    store.save_queue(queue)
    timeouts.schedule_window(window.window_id, starts_at)

    invited = 0
    for u in store.all_users():
        if not u.consent_given or u.current_session_id:
            continue
        try:
            await _bot.send_message(
                u.user_id,
                f"Приглашение на сессию эксперимента\n\n"
                f"Когда: {starts_at.strftime('%d.%m.%Y в %H:%M')}\n"
                f"Длительность: 30-50 минут\n\n"
                f"Для этого режима нужны двое участников одновременно, "
                f"поэтому важно подтвердить заранее.",
                reply_markup=kb_window_confirm(window.window_id),
            )
            window.invited.append(u.user_id)
            invited += 1
        except Exception:
            log.warning("Invite failed for %s", u.user_id)

    queue = store.get_queue()
    for w in queue.scheduled_windows:
        if w.window_id == window.window_id:
            w.invited = window.invited
    store.save_queue(queue)

    await message.answer(
        f"Окно {window.window_id} создано на {starts_at.strftime('%d.%m %H:%M')}.\n"
        f"Приглашено: {invited}"
    )


@router.message(Command("windows"))
async def cmd_windows(message: Message) -> None:
    if message.from_user.id not in settings.admin_ids:
        return
    queue = store.get_queue()
    if not queue.scheduled_windows:
        await message.answer("Окон нет")
        return
    lines = [
        f"{w.window_id} | {w.starts_at} | {w.status} | "
        f"подтвердили {len(w.confirmed)}/{len(w.invited)}"
        for w in queue.scheduled_windows
    ]
    await message.answer("\n".join(lines))


@router.callback_query(F.data.startswith("window:"))
async def cb_window(callback: CallbackQuery) -> None:
    _, answer, window_id = callback.data.split(":")
    await callback.message.edit_reply_markup(reply_markup=None)

    queue, window = _find_window(window_id)
    if window is None:
        await callback.answer("Окно не найдено")
        return

    uid = callback.from_user.id
    if answer == "yes":
        if uid not in window.confirmed:
            window.confirmed.append(uid)
        store.save_queue(queue)
        await callback.message.answer(
            "Записал. Я напишу за 15 минут до начала и в момент старта."
        )
    else:
        window.confirmed = [x for x in window.confirmed if x != uid]
        store.save_queue(queue)
        await callback.message.answer("Хорошо, в этот раз без вас.")

    await callback.answer()


async def remind_window(window_id: str) -> None:
    _, window = _find_window(window_id)
    if window is None or window.status != "OPEN":
        return
    for uid in window.confirmed:
        try:
            await _bot.send_message(
                uid, "Через 15 минут начинается сессия. Будьте на связи."
            )
        except Exception:
            log.warning("Window reminder failed for %s", uid)


async def fire_window(window_id: str) -> None:
    queue, window = _find_window(window_id)
    if window is None or window.status != "OPEN":
        return

    for uid in window.confirmed:
        try:
            await _bot.send_message(
                uid,
                "Сессия начинается. Нажмите /start и выберите роль.\n\n"
                "Кто-то из вас должен выбрать «Быть судьёй», "
                "остальные — «Быть участником».",
            )
        except Exception:
            log.warning("Window fire failed for %s", uid)

    window.status = "CLOSED"
    store.save_queue(queue)
    log.info("Window %s fired for %s users", window_id, len(window.confirmed))
