from __future__ import annotations

import csv
import json
import logging

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, Message

from core.config_matrix import matrix_summary
from settings import EXPORT_DIR, settings
from storage.json_store import store

log = logging.getLogger(__name__)
router = Router()


def is_admin(message: Message) -> bool:
    return message.from_user.id in settings.admin_ids


@router.message(Command("admin"))
async def cmd_admin(message: Message) -> None:
    if not is_admin(message):
        return
    active = store.active_sessions()
    queue = store.get_queue()
    lines = [
        f"Активных сессий: {len(active)}",
        f"В очереди судей: {len(queue.judge_queue)}",
        f"В очереди участников: {len(queue.participant_queue)}",
        "",
        matrix_summary(),
    ]
    await message.answer("\n".join(lines))


@router.message(Command("matrix"))
async def cmd_matrix(message: Message) -> None:
    if not is_admin(message):
        return
    cells = store.get_matrix()
    open_cells = [c for c in cells if c.is_open()]
    lines = [f"Открытых ячеек: {len(open_cells)}", ""]
    for c in open_cells[:30]:
        lines.append(f"{c.cell_id}: {c.completed_n}/{c.target_n} (ошибок {c.failed_n})")
    if len(open_cells) > 30:
        lines.append(f"...и ещё {len(open_cells) - 30}")
    await message.answer("\n".join(lines))


@router.message(Command("sessions"))
async def cmd_sessions(message: Message) -> None:
    if not is_admin(message):
        return
    sessions = store.all_sessions()[-20:]
    lines = [
        f"{s.session_id} | {s.experiment_type} | {s.status.value} | "
        f"раундов {len(s.rounds)}"
        for s in sessions
    ]
    await message.answer("\n".join(lines) or "Сессий пока нет")


@router.message(Command("session"))
async def cmd_session(message: Message) -> None:
    if not is_admin(message):
        return
    parts = message.text.split()
    if len(parts) < 2:
        await message.answer("Использование: /session s_0001")
        return
    session = store.get_session(parts[1])
    if session is None:
        await message.answer("Сессия не найдена")
        return
    payload = json.dumps(session.model_dump(mode="json"), ensure_ascii=False, indent=2)
    await message.answer_document(
        BufferedInputFile(payload.encode("utf-8"), filename=f"{session.session_id}.json")
    )


@router.message(Command("kill"))
async def cmd_kill(message: Message) -> None:
    if not is_admin(message):
        return
    from core.orchestrator import abort_session

    parts = message.text.split()
    if len(parts) < 2:
        await message.answer("Использование: /kill s_0001")
        return
    await abort_session(parts[1], reason="admin_kill")
    await message.answer(f"Сессия {parts[1]} закрыта")


@router.message(Command("toggle"))
async def cmd_toggle(message: Message) -> None:
    if not is_admin(message):
        return
    parts = message.text.split()
    if len(parts) < 2:
        await message.answer("Использование: /toggle <cell_id>")
        return
    cells = store.get_matrix()
    for c in cells:
        if c.cell_id == parts[1]:
            c.enabled = not c.enabled
            store.save_matrix(cells)
            await message.answer(f"{c.cell_id}: enabled={c.enabled}")
            return
    await message.answer("Ячейка не найдена")


@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message) -> None:
    if not is_admin(message):
        return
    text = message.text.partition(" ")[2].strip()
    if not text:
        await message.answer("Использование: /broadcast <текст>")
        return
    sent = 0
    for u in store.all_users():
        if not u.consent_given:
            continue
        try:
            await message.bot.send_message(u.user_id, text)
            sent += 1
        except Exception:
            log.warning("Broadcast failed for %s", u.user_id)
    await message.answer(f"Отправлено: {sent}")


@router.message(Command("export"))
async def cmd_export(message: Message) -> None:
    if not is_admin(message):
        return
    sessions = store.all_sessions()

    json_path = EXPORT_DIR / "sessions.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(
            [s.model_dump(mode="json") for s in sessions], f, ensure_ascii=False, indent=2
        )

    csv_path = EXPORT_DIR / "summary.csv"
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "session_id",
                "cell_id",
                "experiment_type",
                "status",
                "spellcheck",
                "judge_kind",
                "judge_model",
                "judge_heuristic",
                "ai_model",
                "ai_strategy",
                "human_slot",
                "choice",
                "correct",
                "confidence",
                "rounds",
                "uptake_rate",
            ]
        )
        for s in sessions:
            ai_slot = s.ai_slot()
            writer.writerow(
                [
                    s.session_id,
                    s.cell_id,
                    s.experiment_type,
                    s.status.value,
                    s.spellcheck_enabled,
                    s.judge.kind,
                    s.judge.model or "",
                    s.judge.heuristic,
                    s.participants.get(ai_slot).model if s.participants else "",
                    s.participants.get(ai_slot).strategy if s.participants else "",
                    s.human_slot or "",
                    s.verdict.choice or "",
                    s.verdict.correct,
                    s.verdict.confidence or "",
                    len(s.rounds),
                    round(s.advisor_metrics.uptake_rate(), 3),
                ]
            )

    for path in (json_path, csv_path):
        await message.answer_document(
            BufferedInputFile(path.read_bytes(), filename=path.name)
        )
