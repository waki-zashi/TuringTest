from __future__ import annotations

import itertools
import random
from typing import Optional

from settings import settings
from storage.json_store import store
from storage.models import ConfigCell, User


def build_matrix() -> list[ConfigCell]:
    m = settings.matrix
    cells: list[ConfigCell] = []

    for exp in m.experiment_types:
        judge_kind = "ai" if exp == "E3" else "human"
        judge_models = m.judge_models if exp == "E3" else [None]
        advisor_models = m.judge_models if exp == "E2" else [None]

        combos = itertools.product(
            m.judge_heuristics,
            m.participant_strategies,
            m.spellcheck_variants,
            judge_models,
            advisor_models,
            m.participant_models,
        )
        for heur, strat, spell, jm, am, pm in combos:
            parts = [
                exp,
                heur,
                strat,
                "sc1" if spell else "sc0",
                jm or "-",
                am or "-",
                pm,
            ]
            cell_id = "__".join(parts)
            cells.append(
                ConfigCell(
                    cell_id=cell_id,
                    experiment_type=exp,
                    judge_kind=judge_kind,
                    judge_model=jm,
                    judge_heuristic=heur,
                    advisor_model=am,
                    ai_participant_model=pm,
                    ai_participant_strategy=strat,
                    spellcheck_enabled=spell,
                    target_n=m.target_n_per_cell,
                )
            )
    return cells


def init_matrix_if_empty() -> list[ConfigCell]:
    cells = store.get_matrix()
    if not cells:
        cells = build_matrix()
        store.save_matrix(cells)
    return cells


def open_cells(exclude_for: Optional[list[User]] = None) -> list[ConfigCell]:
    cells = [c for c in store.get_matrix() if c.is_open()]
    if exclude_for:
        blocked = set()
        for u in exclude_for:
            blocked.update(u.blocked_cells)
        cells = [c for c in cells if c.cell_id not in blocked]
    return cells


def pick_cell(
    experiment_types: list[str], exclude_for: Optional[list[User]] = None
) -> Optional[ConfigCell]:
    candidates = [
        c for c in open_cells(exclude_for) if c.experiment_type in experiment_types
    ]
    if not candidates:
        return None
    top = max(c.deficit() for c in candidates)
    best = [c for c in candidates if c.deficit() == top]
    return random.choice(best)


def available_roles(user: User) -> list[str]:
    cells = open_cells(exclude_for=[user])
    roles: set[str] = set()

    if any(c.experiment_type == "E3" for c in cells):
        roles.add("participant")

    if any(c.experiment_type in ("E1", "E2") for c in cells):
        roles.add("participant")
        roles.add("judge")

    return sorted(roles)


def record_result(cell_id: str, success: bool) -> None:
    cells = store.get_matrix()
    for c in cells:
        if c.cell_id == cell_id:
            if success:
                c.completed_n += 1
            else:
                c.failed_n += 1
            break
    store.save_matrix(cells)


def matrix_summary() -> str:
    cells = store.get_matrix()
    total = sum(c.target_n for c in cells)
    done = sum(c.completed_n for c in cells)
    failed = sum(c.failed_n for c in cells)
    open_n = len([c for c in cells if c.is_open()])
    lines = [
        f"Ячеек всего: {len(cells)}",
        f"Открыто: {open_n}",
        f"Собрано сессий: {done} / {total}",
        f"Неудачных: {failed}",
    ]
    return "\n".join(lines)
