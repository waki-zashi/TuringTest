from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message

from bot.keyboards import (
    kb_confirm,
    kb_consent,
    kb_notify,
    kb_role_select,
    kb_show_consent,
)
from bot.messages import msg
from core.config_matrix import available_roles
from settings import settings
from storage.json_store import store
from storage.models import User, UserState, utcnow

log = logging.getLogger(__name__)
router = Router()


def get_or_create_user(message: Message) -> User:
    user = store.get_user(message.from_user.id)
    if user is None:
        user = User(
            user_id=message.from_user.id,
            username=message.from_user.username,
            display_name=message.from_user.full_name,
            is_admin=message.from_user.id in settings.admin_ids,
        )
        store.save_user(user)
    return user


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    user = get_or_create_user(message)
    user.last_active_at = utcnow()

    if user.current_session_id:
        await message.answer(msg("ALREADY_IN_SESSION"))
        return

    if not user.consent_given:
        user.state = UserState.CONSENT_PENDING
        store.save_user(user)
        await message.answer(msg("WELCOME"), reply_markup=kb_show_consent())
        return

    await offer_roles(message, user)


async def offer_roles(message: Message, user: User) -> None:
    roles = available_roles(user)
    if not roles:
        await message.answer(msg("ALL_CELLS_CLOSED"), reply_markup=kb_notify())
        return

    user.state = UserState.CHOOSING_ROLE
    store.save_user(user)
    await message.answer(msg("ROLE_SELECT"), reply_markup=kb_role_select(roles))


@router.callback_query(F.data == "consent:show")
async def cb_consent_show(callback: CallbackQuery) -> None:
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(msg("CONSENT"), reply_markup=kb_consent())
    await callback.answer()


@router.callback_query(F.data == "consent:yes")
async def cb_consent_yes(callback: CallbackQuery) -> None:
    user = store.get_user(callback.from_user.id)
    user.consent_given = True
    user.consent_at = utcnow()
    store.save_user(user)
    await callback.message.edit_reply_markup(reply_markup=None)
    await offer_roles(callback.message, user)
    await callback.answer()


@router.callback_query(F.data == "consent:no")
async def cb_consent_no(callback: CallbackQuery) -> None:
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(msg("CONSENT_DECLINED"))
    await callback.answer()


@router.callback_query(F.data == "role:help")
async def cb_role_help(callback: CallbackQuery) -> None:
    await callback.message.answer(msg("ROLE_HELP"))
    await callback.answer()


@router.callback_query(F.data == "notify:on")
async def cb_notify_on(callback: CallbackQuery) -> None:
    user = store.get_user(callback.from_user.id)
    user.notify_on_open = True
    store.save_user(user)
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(msg("NOTIFY_ON"))
    await callback.answer()


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(msg("HELP"))


@router.message(Command("resume"))
async def cmd_resume(message: Message) -> None:
    from core.orchestrator import resume_session

    user = store.get_user(message.from_user.id)
    if not user or not user.current_session_id:
        await message.answer(msg("NO_ACTIVE_SESSION"))
        return

    session = store.get_session(user.current_session_id)
    if session is None:
        user.current_session_id = None
        store.save_user(user)
        await message.answer(msg("NO_ACTIVE_SESSION"))
        return

    ok = await resume_session(session.session_id)
    if not ok:
        await message.answer(msg("NO_ACTIVE_SESSION"))
        return

    done = len([r for r in session.rounds if r.released_at])
    await message.answer(
        msg("SESSION_RESTORED", n=done + 1, total=settings.session.rounds_total)
    )


@router.message(Command("status"))
async def cmd_status(message: Message) -> None:
    user = store.get_user(message.from_user.id)
    if not user or not user.current_session_id:
        await message.answer(msg("NOT_IN_SESSION"))
        return
    session = store.get_session(user.current_session_id)
    if session is None:
        await message.answer(msg("NOT_IN_SESSION"))
        return
    await message.answer(
        f"Сессия: {session.session_id}\n"
        f"Статус: {session.status.value}\n"
        f"Раунд: {len(session.rounds)} из {settings.session.rounds_total}\n"
        f"Ваша роль: {user.current_role}"
    )


@router.message(Command("stop"))
async def cmd_stop(message: Message) -> None:
    user = store.get_user(message.from_user.id)
    if not user or not user.current_session_id:
        await message.answer(msg("NOT_IN_SESSION"))
        return
    await message.answer(msg("STOP_CONFIRM"), reply_markup=kb_confirm("stop"))


@router.message(Command("delete_me"))
async def cmd_delete_me(message: Message) -> None:
    await message.answer(msg("DELETE_CONFIRM"), reply_markup=kb_confirm("delete"))


@router.callback_query(F.data.startswith("confirm:"))
async def cb_confirm(callback: CallbackQuery) -> None:
    _, action, answer = callback.data.split(":")
    await callback.message.edit_reply_markup(reply_markup=None)

    if answer == "no":
        await callback.answer("Отменено")
        return

    from core.orchestrator import abort_session

    user = store.get_user(callback.from_user.id)

    if action == "stop" and user.current_session_id:
        await abort_session(user.current_session_id, reason="user_stop",
                            initiator=user.user_id)
        await callback.message.answer(msg("STOPPED_BY_YOU"))

    elif action == "delete":
        if user.current_session_id:
            await abort_session(user.current_session_id, reason="user_delete",
                                initiator=user.user_id)
        store.delete_user(user.user_id)
        await callback.message.answer(msg("DELETED"))

    await callback.answer()
