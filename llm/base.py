from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Protocol

import httpx

from settings import PROMPTS_DIR, settings

log = logging.getLogger(__name__)


class LLMError(Exception):
    pass


class LLMProvider(Protocol):
    async def complete(
        self,
        system: str,
        messages: list[dict],
        max_tokens: int,
        temperature: float,
    ) -> str: ...


def load_prompt(name: str) -> str:
    path: Path = PROMPTS_DIR / f"{name}.txt"
    if not path.exists():
        raise FileNotFoundError(f"Prompt not found: {path}")
    return path.read_text(encoding="utf-8").strip()


async def complete_with_retry(
    provider: LLMProvider,
    system: str,
    messages: list[dict],
    max_tokens: int | None = None,
    temperature: float | None = None,
) -> str:
    max_tokens = max_tokens or settings.llm.max_tokens
    temperature = temperature if temperature is not None else settings.llm.temperature

    last_error: Exception | None = None
    for attempt in range(settings.llm.max_retries):
        try:
            return await provider.complete(
                system=system,
                messages=messages,
                max_tokens=max_tokens,
                temperature=min(temperature + 0.1 * attempt, 1.3),
            )
        except (httpx.HTTPError, LLMError) as exc:
            last_error = exc
            wait = 2**attempt
            log.warning("LLM attempt %s failed: %s, retrying in %ss", attempt + 1, exc, wait)
            await asyncio.sleep(wait)

    raise LLMError(f"All retries exhausted: {last_error}")
