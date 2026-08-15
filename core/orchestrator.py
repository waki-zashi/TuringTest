from __future__ import annotations

import asyncio
import logging
import random
from typing import Optional

from aiogram import Bot

from bot.messages import msg
from core.config_matrix import pick_cell, record_result
from core.memory import drop_memory, get_memory
from core.normalizer import normalize, spellcheck, typo_rate
from core.timeouts import spawn_reminder
from llm import agents
from settings import settings
from storage.json_store import store
from storage.models import (
    AdvisorOutput,
    AnswerRecord,
    JudgeSpec,
    ParticipantSpec,
    QuestionRecord,
    Round,
    Session,
    SessionStatus,
    User,
    UserState,
    utcnow,
)

log = logging.getLogger(__name__)

_bot: Optional[Bot] = None
_answer_events: dict[str, asyncio.Event] = {}
_pending_answers: dict[str, str] = {}
_session_tasks: dict[str, asyncio.Task] = {}


class ParticipantDropout(Exception):
    def __init__(self, user_id: int) -> None:
        self.user_id = user_id
        super().__init__(f"Participant {user_id} dropped out")


class AnswerTimeout(Exception):
    def __init__(self, user_id: Optional[int]) -> None:
        self.user_id = user_id
        super().__init__(f"Timeout waiting for {user_id}")


def bind_bot(bot: Bot) -> None:
    global _bot
    _bot = bot


def _key(session_id: str, slot: str) -> str:
    return f"{session_id}:{slot}"


def _pick_slots(seed: int) -> tuple[str, str]:
    rng = random.Random(seed)
    human_slot = rng.choice(["A", "B"])
    return human_slot, ("B" if human_slot == "A" else "A")


async def create_session_e3(user: User) -> Optional[Session]:
    cell = pick_cell(["E3"], exclude_for=[user])
    if cell is None:
        return None

    seed = random.randint(1, 10**6)
    human_slot, ai_slot = _pick_slots(seed)

    session = Session(
        session_id=store.next_session_id(),
        cell_id=cell.cell_id,
        experiment_type="E3",
        spellcheck_enabled=cell.spellcheck_enabled,
        judge=JudgeSpec(kind="ai", model=cell.judge_model, heuristic=cell.judge_heuristic),
        assignment_seed=seed,
        human_slot=human_slot,
    )
    session.participants[human_slot] = ParticipantSpec(kind="human", user_id=user.user_id)
    session.participants[ai_slot] = ParticipantSpec(
        kind="ai",
        model=cell.ai_participant_model,
        strategy=cell.ai_participant_strategy,
    )
    store.save_session(session)
    return session


async def create_session_human_judge(judge: User, participant: User) -> Optional[Session]:
    cell = pick_cell(["E1", "E2"], exclude_for=[judge, participant])
    if cell is None:
        return None

    seed = random.randint(1, 10**6)
    human_slot, ai_slot = _pick_slots(seed)

    judge_spec = JudgeSpec(
        kind="human", user_id=judge.user_id, heuristic=cell.judge_heuristic
    )
    if cell.experiment_type == "E2":
        judge_spec.advisor.enabled = True
        judge_spec.advisor.model = cell.advisor_model
        judge_spec.advisor.heuristic = cell.judge_heuristic

    session = Session(
        session_id=store.next_session_id(),
        cell_id=cell.cell_id,
        experiment_type=cell.experiment_type,
        spellcheck_enabled=cell.spellcheck_enabled,
        judge=judge_spec,
        assignment_seed=seed,
        human_slot=human_slot,
    )
    session.participants[human_slot] = ParticipantSpec(
        kind="human", user_id=participant.user_id
    )
    session.participants[ai_slot] = ParticipantSpec(
        kind="ai",
        model=cell.ai_participant_model,
        strategy=cell.ai_participant_strategy,
    )
    store.save_session(session)
    return session


async def start_session(session: Session) -> None:
    session.status = SessionStatus.RUNNING
    if session.started_at is None:
        session.started_at = utcnow()
    store.save_session(session)

    for uid in session.human_user_ids():
        u = store.get_user(uid)
        if u:
            u.current_session_id = session.session_id
            store.save_user(u)

    launch(session.session_id)


def launch(session_id: str, start_round: int = 1) -> None:
    task = asyncio.create_task(run_session(session_id, start_round))
    _session_tasks[session_id] = task
    task.add_done_callback(lambda _: _session_tasks.pop(session_id, None))


async def resume_session(session_id: str) -> bool:
    session = store.get_session(session_id)
    if session is None:
        return False
    if session.status not in (SessionStatus.PAUSED, SessionStatus.RUNNING):
        return False
    if session_id in _session_tasks:
        return True

    completed = len([r for r in session.rounds if r.released_at])
    session.rounds = session.rounds[:completed]
    session.status = SessionStatus.RUNNING
    store.save_session(session)

    if completed >= settings.session.rounds_total:
        session.status = SessionStatus.AWAITING_VERDICT
        store.save_session(session)
        await collect_verdict(session)
        return True

    launch(session_id, start_round=completed + 1)
    return True


async def run_session(session_id: str, start_round: int = 1) -> None:
    try:
        for index in range(start_round, settings.session.rounds_total + 1):
            session = store.get_session(session_id)
            if session is None or session.status != SessionStatus.RUNNING:
                return
            await run_round(session, index)

        session = store.get_session(session_id)
        if session is None:
            return
        session.status = SessionStatus.AWAITING_VERDICT
        store.save_session(session)
        await collect_verdict(session)

    except asyncio.CancelledError:
        log.info("Session %s cancelled", session_id)
        raise
    except AnswerTimeout as exc:
        await timeout_session(session_id, exc.user_id)
    except ParticipantDropout as exc:
        await abort_session(session_id, reason="dropout", initiator=exc.user_id)
    except Exception as exc:
        log.exception("Session %s failed", session_id)
        await fail_session(session_id, str(exc))


async def run_round(session: Session, index: int) -> None:
    memory = get_memory(session.session_id)
    rnd = Round(index=index)
    session.rounds.append(rnd)

    advice = None
    if session.experiment_type == "E2":
        advice = await build_advice(session, memory)
        rnd.advisor_output = advice
        session.advisor_metrics.rounds_with_suggestion += 1
        await send_advice(session.judge.user_id, advice)

    question_raw = await obtain_question(session, memory, index)
    source = classify_question_source(session, question_raw, advice)
    rnd.question = QuestionRecord(
        raw=question_raw, normalized=normalize(question_raw), source=source
    )
    _update_advisor_metrics(session, source)

    memory.append_question(rnd.question.normalized)
    store.save_session(session)

    human_slot = session.human_slot
    ai_slot = session.ai_slot()

    human_task = asyncio.create_task(
        collect_human_answer(session, human_slot, rnd.question.normalized, index)
    )
    ai_task = asyncio.create_task(collect_ai_answer(session, memory, ai_slot))

    try:
        human_ans, ai_ans = await asyncio.gather(human_task, ai_task)
    except BaseException:
        for t in (human_task, ai_task):
            if not t.done():
                t.cancel()
        raise

    rnd.answers[human_slot] = human_ans
    rnd.answers[ai_slot] = ai_ans
    rnd.released_at = utcnow()

    memory.append_answers(
        rnd.answers["A"].delivered(), rnd.answers["B"].delivered(), ai_slot
    )
    memory.persist()
    store.save_session(session)

    if session.judge.kind == "human":
        await deliver_answers(session, index, rnd)


async def obtain_question(session: Session, memory, index: int) -> str:
    if session.judge.kind == "ai":
        return await agents.judge_next_question(
            memory, session.judge.model, session.judge.heuristic
        )

    await _bot.send_message(
        session.judge.user_id,
        msg("ROUND_HEADER_J", n=index, total=settings.session.rounds_total),
    )
    return await wait_for_text(
        session.session_id,
        "judge",
        settings.timeouts.judge_question_min,
        notify_user_id=session.judge.user_id,
    )


async def collect_human_answer(
    session: Session, slot: str, question: str, index: int
) -> AnswerRecord:
    uid = session.participants[slot].user_id
    started = asyncio.get_event_loop().time()

    await _bot.send_message(
        uid,
        msg(
            "ROUND_HEADER_P",
            n=index,
            total=settings.session.rounds_total,
            question=question,
            timeout=settings.timeouts.participant_answer_min,
        ),
    )
    raw = await wait_for_text(
        session.session_id,
        slot,
        settings.timeouts.participant_answer_min,
        notify_user_id=uid,
    )
    latency = asyncio.get_event_loop().time() - started

    normalized = normalize(raw)
    rate = typo_rate(normalized)
    checked = spellcheck(normalized) if session.spellcheck_enabled else None

    await _bot.send_message(uid, msg("ANSWER_ACCEPTED"))

    return AnswerRecord(
        raw=raw,
        normalized=normalized,
        spellchecked=checked,
        typo_rate=rate,
        latency_sec=latency,
        char_count_raw=len(raw),
        char_count_norm=len(normalized),
        low_effort=len(normalized) < settings.session.answer_min_chars * 1.5,
    )


async def collect_ai_answer(session: Session, memory, slot: str) -> AnswerRecord:
    spec = session.participants[slot]
    started = asyncio.get_event_loop().time()
    raw = await agents.participant_answer(memory, spec.model, spec.strategy)
    latency = asyncio.get_event_loop().time() - started

    normalized = normalize(raw)
    checked = spellcheck(normalized) if session.spellcheck_enabled else None

    return AnswerRecord(
        raw=raw,
        normalized=normalized,
        spellchecked=checked,
        typo_rate=typo_rate(normalized),
        latency_sec=latency,
        char_count_raw=len(raw),
        char_count_norm=len(normalized),
    )


async def deliver_answers(session: Session, index: int, rnd: Round) -> None:
    await _bot.send_message(
        session.judge.user_id,
        msg(
            "ANSWERS_DELIVERED",
            n=index,
            a=rnd.answers["A"].delivered(),
            b=rnd.answers["B"].delivered(),
        ),
    )


async def build_advice(session: Session, memory) -> AdvisorOutput:
    data = await agents.advisor_advice(
        memory, session.judge.advisor.model, session.judge.advisor.heuristic
    )
    return AdvisorOutput(
        suggested_questions=data.get("questions", []),
        analysis_prev_round=data.get("analysis"),
    )


async def send_advice(user_id: int, advice: AdvisorOutput) -> None:
    numbered = "\n".join(
        f"{i}. {q}" for i, q in enumerate(advice.suggested_questions, start=1)
    )
    analysis = advice.analysis_prev_round or "Первый раунд, разбирать пока нечего."
    await _bot.send_message(
        user_id, msg("ADVISOR_OUTPUT", analysis=analysis, questions=numbered)
    )


def classify_question_source(session: Session, question: str, advice) -> str:
    if session.judge.kind == "ai":
        return "ai_generated"
    if advice is None or not advice.suggested_questions:
        return "own"

    norm_q = _simplify(question)
    for suggestion in advice.suggested_questions:
        norm_s = _simplify(suggestion)
        if norm_q == norm_s:
            return "advisor_verbatim"
        if _similarity(norm_q, norm_s) > 0.75:
            return "advisor_modified"
    return "own"


def _simplify(text: str) -> str:
    return " ".join(text.lower().split())


def _similarity(a: str, b: str) -> float:
    set_a, set_b = set(a.split()), set(b.split())
    if not set_a or not set_b:
        return 0.0
    return len(set_a & set_b) / len(set_a | set_b)


def _update_advisor_metrics(session: Session, source: str) -> None:
    m = session.advisor_metrics
    if source == "advisor_verbatim":
        m.verbatim_used += 1
    elif source == "advisor_modified":
        m.modified_used += 1
    elif source == "own" and session.experiment_type == "E2":
        m.ignored += 1


async def collect_verdict(session: Session) -> None:
    if session.judge.kind == "ai":
        memory = get_memory(session.session_id)
        data = await agents.judge_verdict(
            memory, session.judge.model, session.judge.heuristic
        )
        session.verdict.choice = data.get("choice")
        session.verdict.confidence = data.get("confidence")
        session.verdict.explanation_raw = data.get("explanation")
        session.verdict.ts = utcnow()
        session.verdict.correct = session.verdict.choice == session.human_slot
        store.save_session(session)
        await finish_session(session)
    else:
        from bot.keyboards import kb_verdict

        u = store.get_user(session.judge.user_id)
        if u:
            u.state = UserState.J_VERDICT
            store.save_user(u)
        await _bot.send_message(
            session.judge.user_id, msg("VERDICT_PROMPT"), reply_markup=kb_verdict()
        )


async def finish_session(session: Session) -> None:
    session.status = SessionStatus.DEBRIEFING
    session.finished_at = utcnow()
    store.save_session(session)

    outcome_j = "Вы угадали." if session.verdict.correct else "На этот раз не угадали."
    outcome_p = (
        "Вас определили верно."
        if session.verdict.correct
        else "Вас не определили — судья ошибся."
    )

    if session.judge.kind == "human":
        await _safe_send(
            session.judge.user_id,
            msg(
                "DEBRIEF_JUDGE",
                choice=session.verdict.choice,
                truth=session.human_slot,
                outcome=outcome_j,
            ),
        )

    human_pid = session.human_participant_id()
    if human_pid:
        await _safe_send(
            human_pid,
            msg(
                "DEBRIEF_PARTICIPANT",
                judge_kind="человек" if session.judge.kind == "human" else "языковая модель",
                choice=session.verdict.choice,
                your_slot=session.human_slot,
                outcome=outcome_p,
            ),
        )

    session.status = SessionStatus.COMPLETED
    store.save_session(session)
    record_result(session.cell_id, success=True)
    _release_users(session, completed=True)
    drop_memory(session.session_id)


async def abort_session(session_id: str, reason: str, initiator: int | None = None) -> None:
    session = store.get_session(session_id)
    if session is None:
        return

    _cancel_task(session_id)
    _wake_all(session_id)

    session.status = SessionStatus.ABORTED
    session.abort_reason = reason
    session.finished_at = utcnow()
    store.save_session(session)

    for uid in session.human_user_ids():
        if uid != initiator:
            await _safe_send(uid, msg("STOPPED_BY_OTHER"))

    record_result(session.cell_id, success=False)
    _release_users(session, completed=False)
    drop_memory(session_id)


async def timeout_session(session_id: str, culprit: Optional[int]) -> None:
    session = store.get_session(session_id)
    if session is None:
        return

    _wake_all(session_id)

    session.status = SessionStatus.TIMEOUT
    session.abort_reason = "timeout"
    session.finished_at = utcnow()
    store.save_session(session)

    for uid in session.human_user_ids():
        key = "TIMEOUT_YOU" if uid == culprit else "TIMEOUT_OTHER"
        await _safe_send(uid, msg(key))

    record_result(session.cell_id, success=False)
    _release_users(session, completed=False)
    drop_memory(session_id)


async def fail_session(session_id: str, error: str) -> None:
    session = store.get_session(session_id)
    if session is None:
        return

    _cancel_task(session_id)
    _wake_all(session_id)

    session.status = SessionStatus.ERROR
    session.errors.append(error)
    session.finished_at = utcnow()
    store.save_session(session)

    for uid in session.human_user_ids():
        await _safe_send(uid, msg("UNEXPECTED_ERROR"))
    for admin_id in settings.admin_ids:
        await _safe_send(admin_id, f"Сессия {session_id} упала: {error[:300]}")

    record_result(session.cell_id, success=False)
    _release_users(session, completed=False)
    drop_memory(session_id)


async def pause_session(session_id: str) -> None:
    session = store.get_session(session_id)
    if session is None:
        return
    _cancel_task(session_id)
    _wake_all(session_id)
    session.status = SessionStatus.PAUSED
    store.save_session(session)


def _cancel_task(session_id: str) -> None:
    task = _session_tasks.pop(session_id, None)
    if task and not task.done():
        task.cancel()


def _wake_all(session_id: str) -> None:
    for key in list(_answer_events):
        if key.startswith(f"{session_id}:"):
            _pending_answers.pop(key, None)
            event = _answer_events.pop(key, None)
            if event:
                event.set()


async def _safe_send(user_id: int, text: str, **kwargs) -> None:
    if _bot is None:
        return
    try:
        await _bot.send_message(user_id, text, **kwargs)
    except Exception:
        log.warning("Failed to send message to %s", user_id)


def _release_users(session: Session, completed: bool) -> None:
    for uid in session.human_user_ids():
        u = store.get_user(uid)
        if u is None:
            continue
        u.current_session_id = None
        u.current_role = None
        u.state = UserState.IDLE
        if session.cell_id not in u.blocked_cells:
            u.blocked_cells.append(session.cell_id)
        if completed:
            u.total_completed += 1
        else:
            u.total_aborted += 1
        store.save_user(u)


async def wait_for_text(
    session_id: str,
    slot: str,
    timeout_min: int,
    notify_user_id: Optional[int] = None,
) -> str:
    key = _key(session_id, slot)
    event = asyncio.Event()
    _answer_events[key] = event
    reminder = spawn_reminder(notify_user_id, timeout_min)

    try:
        await asyncio.wait_for(event.wait(), timeout=timeout_min * 60)
        text = _pending_answers.pop(key, None)
        if text is None:
            raise ParticipantDropout(notify_user_id or 0)
        return text
    except asyncio.TimeoutError:
        raise AnswerTimeout(notify_user_id)
    finally:
        if reminder and not reminder.done():
            reminder.cancel()
        _answer_events.pop(key, None)


def submit_text(session_id: str, slot: str, text: str) -> bool:
    key = _key(session_id, slot)
    event = _answer_events.get(key)
    if event is None:
        return False
    _pending_answers[key] = text
    event.set()
    return True


def is_waiting(session_id: str, slot: str) -> bool:
    return _key(session_id, slot) in _answer_events
