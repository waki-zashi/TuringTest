from __future__ import annotations

import json
import re

from core.memory import SessionMemory
from core.normalizer import (
    contains_ai_disclosure,
    normalize,
    truncate_at_sentence,
)
from llm.base import LLMError, complete_with_retry, load_prompt
from llm.providers.registry import get_provider
from settings import settings


async def judge_next_question(memory: SessionMemory, model_key: str, heuristic: str) -> str:
    provider = get_provider(model_key)
    system = load_prompt(f"judge_{heuristic}")
    messages = memory.judge + [
        {"role": "user", "content": "Задайте следующий вопрос обоим участникам. "
                                    "Ответьте только текстом вопроса, без пояснений."}
    ]
    text = await complete_with_retry(provider, system, messages, max_tokens=300)
    return normalize(text)


async def judge_verdict(memory: SessionMemory, model_key: str, heuristic: str) -> dict:
    provider = get_provider(model_key)
    system = load_prompt(f"judge_{heuristic}")
    instruction = (
        "Раунды завершены. Вынесите решение.\n"
        "Ответьте строго в формате JSON без markdown и без пояснений:\n"
        '{"choice": "A" или "B", "confidence": число от 1 до 5, '
        '"explanation": "развёрнутое обоснование"}'
    )
    messages = memory.judge + [{"role": "user", "content": instruction}]
    text = await complete_with_retry(provider, system, messages, max_tokens=1200,
                                     temperature=0.4)
    return _parse_json_block(text)


async def participant_answer(
    memory: SessionMemory, model_key: str, strategy: str, attempt: int = 0
) -> str:
    provider = get_provider(model_key)
    system = load_prompt(f"participant_{strategy}")
    text = await complete_with_retry(provider, system, memory.ai_participant)
    text = normalize(text)

    if contains_ai_disclosure(text) and attempt < 2:
        return await participant_answer(memory, model_key, strategy, attempt + 1)

    if len(text) > settings.session.answer_max_chars:
        if attempt < 2:
            return await participant_answer(memory, model_key, strategy, attempt + 1)
        text = truncate_at_sentence(text, settings.session.answer_max_chars)

    if len(text) < settings.session.answer_min_chars and attempt < 2:
        return await participant_answer(memory, model_key, strategy, attempt + 1)

    return text


async def advisor_advice(memory: SessionMemory, model_key: str, heuristic: str) -> dict:
    provider = get_provider(model_key)
    system = load_prompt("advisor").replace("{HEURISTIC_BLOCK}", _heuristic_block(heuristic))
    instruction = (
        "Дайте рекомендацию судье на следующий раунд.\n"
        "Ответьте строго в формате JSON без markdown:\n"
        '{"analysis": "разбор предыдущего раунда или null", '
        '"questions": ["вопрос 1", "вопрос 2", "вопрос 3"]}'
    )
    messages = memory.advisor + [{"role": "user", "content": instruction}]
    text = await complete_with_retry(provider, system, messages, max_tokens=900,
                                     temperature=0.7)
    return _parse_json_block(text)


def _heuristic_block(heuristic: str) -> str:
    if heuristic == "neutral":
        return ""
    try:
        full = load_prompt(f"judge_{heuristic}")
    except FileNotFoundError:
        return ""
    marker = "Рабочая гипотеза"
    idx = full.find(marker)
    return full[idx:] if idx >= 0 else ""


def _parse_json_block(text: str) -> dict:
    cleaned = re.sub(r"```(?:json)?", "", text).strip()
    match = re.search(r"\{.*\}", cleaned, re.S)
    if not match:
        raise LLMError(f"No JSON found in response: {text[:200]}")
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise LLMError(f"Bad JSON: {match.group(0)[:200]}") from exc
