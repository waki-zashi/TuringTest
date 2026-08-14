from __future__ import annotations

import asyncio
import logging
from typing import Optional

from aiogram import Bot

from bot.keyboards import kb_ready
from bot.messages import msg
from core import orchestrator
from settings import settings
from storage.json_store import store
from storage.models import QueueEntry, User, UserState

log = logging.getLogger(__name__)

_bot: Optional[Bot] = None


def bind_bot(bot: Bot) -> None:
    global _bot
    _bot = bot


async def enqueue(user: User, role: str) -> None:
    queue = store.get_queue()
    entry = QueueEntry(user_id=user.user_id)

    if role == "judge":
        if not any(e.user_id == user.user_id for e in queue.judge_queue):
            queue.judge_queue.append(entry)
    else:
        if not any(e.user_id == user.user_id for e in queue.participant_queue):
            queue.participant_queue.append(entry)

    store.save_queue(queue)

    user.state = UserState.IN_QUEUE
    user.current_role = role
    store.save_user(user)

    await try_match()


async def dequeue(user_id: int) -> None:
    queue = store.get_queue()
    queue.judge_queue = [e for e in queue.judge_queue if e.user_id != user_id]
    queue.participant_queue = [
        e for e in queue.participant_queue if e.user_id != user_id
    ]
    store.save_queue(queue)


async def try_match() -> None:
    queue = store.get_queue()
    if not queue.judge_queue or not queue.participant_queue:
        return

    for j_entry in list(queue.judge_queue):
        for p_entry in list(queue.participant_queue):
            if j_entry.user_id == p_entry.user_id:
                continue

            judge = store.get_user(j_entry.user_id)
            participant = store.get_user(p_entry.user_id)
            if judge is None or participant is None:
                continue
            if judge.current_session_id or participant.current_session_id:
                continue

            session = await orchestrator.create_session_human_judge(judge, participant)
            if session is None:
                continue

            await dequeue(judge.user_id)
            await dequeue(participant.user_id)
            await _brief_pair(session, judge, participant)
            return


async def _brief_pair(session, judge: User, participant: User) -> None:
    judge.current_session_id = session.session_id
    judge.current_role = "judge"
    judge.state = UserState.READING_BRIEF
    store.save_user(judge)

    participant.current_session_id = session.session_id
    participant.current_role = "participant"
    participant.state = UserState.READING_BRIEF
    store.save_user(participant)

    brief = msg(
        "BRIEF_JUDGE",
        rounds=settings.session.rounds_total,
        timeout=settings.timeouts.judge_question_min,
    )
    if session.judge.heuristic == "embodied":
        brief += msg("BRIEF_JUDGE_EMBODIED")
    elif session.judge.heuristic == "emotion_skeptic":
        brief += msg("BRIEF_JUDGE_EMOTION_SKEPTIC")
    if session.experiment_type == "E2":
        brief += msg("BRIEF_JUDGE_E2_ADDENDUM")

    await _bot.send_message(judge.user_id, msg("MATCH_FOUND"))
    await _bot.send_message(judge.user_id, brief, reply_markup=kb_ready())

    await _bot.send_message(participant.user_id, msg("MATCH_FOUND"))
    await _bot.send_message(
        participant.user_id,
        msg(
            "BRIEF_PARTICIPANT",
            min_chars=settings.session.answer_min_chars,
            max_chars=settings.session.answer_max_chars,
            timeout=settings.timeouts.participant_answer_min,
            rounds=settings.session.rounds_total,
        ),
        reply_markup=kb_ready(),
    )


async def matchmaker_loop() -> None:
    while True:
        try:
            await try_match()
        except Exception:
            log.exception("Matchmaker loop error")
        await asyncio.sleep(30)
