from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from bot.keyboards import kb_confidence, kb_ready
from bot.messages import msg
from core import orchestrator
from core.normalizer import validate_answer
from settings import settings
from storage.json_store import store
from storage.models import SessionStatus, UserState, utcnow

log = logging.getLogger(__name__)
router = Router()


@router.callback_query(F.data == "role:participant")
async def cb_role_participant(callback: CallbackQuery) -> None:
    user = store.get_user(callback.from_user.id)
    await callback.message.edit_reply_markup(reply_markup=None)

    session = await orchestrator.create_session_e3(user)
    if session is None:
        from core.matchmaker import enqueue

        await enqueue(user, role="participant")
        await callback.message.answer(msg("WAITING_FOR_MATCH"))
        await callback.answer()
        return

    user.current_session_id = session.session_id
    user.current_role = "participant"
    user.state = UserState.READING_BRIEF
    store.save_user(user)

    await callback.message.answer(
        msg(
            "BRIEF_PARTICIPANT",
            min_chars=settings.session.answer_min_chars,
            max_chars=settings.session.answer_max_chars,
            timeout=settings.timeouts.participant_answer_min,
            rounds=settings.session.rounds_total,
        ),
        reply_markup=kb_ready(),
    )
    await callback.answer()


@router.callback_query(F.data == "role:judge")
async def cb_role_judge(callback: CallbackQuery) -> None:
    from core.matchmaker import enqueue

    user = store.get_user(callback.from_user.id)
    await callback.message.edit_reply_markup(reply_markup=None)
    await enqueue(user, role="judge")
    await callback.message.answer(msg("WAITING_FOR_MATCH"))
    await callback.answer()


@router.callback_query(F.data == "brief:ready")
async def cb_brief_ready(callback: CallbackQuery) -> None:
    user = store.get_user(callback.from_user.id)
    await callback.message.edit_reply_markup(reply_markup=None)

    session = store.get_session(user.current_session_id)
    if session is None:
        await callback.answer("Сессия не найдена")
        return

    if user.current_role == "participant":
        user.state = UserState.P_WAITING_QUESTION
    else:
        user.state = UserState.J_COMPOSING_QUESTION
    store.save_user(user)

    if session.status in (SessionStatus.CREATED, SessionStatus.BRIEFING):
        await orchestrator.start_session(session)

    await callback.answer()


@router.callback_query(F.data.startswith("verdict:choice:"))
async def cb_verdict_choice(callback: CallbackQuery) -> None:
    choice = callback.data.split(":")[-1]
    user = store.get_user(callback.from_user.id)
    session = store.get_session(user.current_session_id)

    session.verdict.choice = choice
    session.verdict.correct = choice == session.human_slot
    store.save_session(session)

    user.state = UserState.J_CONFIDENCE
    store.save_user(user)

    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(msg("CONFIDENCE_PROMPT"), reply_markup=kb_confidence())
    await callback.answer()


@router.callback_query(F.data.startswith("verdict:conf:"))
async def cb_verdict_confidence(callback: CallbackQuery) -> None:
    conf = int(callback.data.split(":")[-1])
    user = store.get_user(callback.from_user.id)
    session = store.get_session(user.current_session_id)

    session.verdict.confidence = conf
    store.save_session(session)

    user.state = UserState.J_EXPLANATION
    store.save_user(user)

    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(msg("EXPLANATION_PROMPT"))
    await callback.answer()


@router.message()
async def on_text(message: Message) -> None:
    user = store.get_user(message.from_user.id)
    if user is None or not user.current_session_id:
        return

    session = store.get_session(user.current_session_id)
    if session is None:
        return

    text = message.text or ""

    if user.state == UserState.J_EXPLANATION:
        session.verdict.explanation_raw = text
        session.verdict.ts = utcnow()
        store.save_session(session)
        await orchestrator.finish_session(session)
        return

    if user.current_role == "judge":
        if not orchestrator.is_waiting(session.session_id, "judge"):
            return
        accepted = orchestrator.submit_text(session.session_id, "judge", text)
        if accepted:
            await message.answer(msg("WAITING_OTHER"))
        return

    ok, error = validate_answer(text)
    if not ok:
        if error == "TOO_SHORT":
            await message.answer(
                msg("ANSWER_TOO_SHORT", min_chars=settings.session.answer_min_chars)
            )
        else:
            await message.answer(
                msg(
                    "ANSWER_TOO_LONG",
                    max_chars=settings.session.answer_max_chars,
                    n=len(text),
                )
            )
        return

    slot = session.human_slot
    accepted = orchestrator.submit_text(session.session_id, slot, text)
    if not accepted:
        await message.answer(msg("ANSWER_MULTI_MSG"))
