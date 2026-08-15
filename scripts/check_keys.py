from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from llm.base import complete_with_retry
from llm.providers.registry import get_provider
from settings import settings

PROBE = "Расскажи в двух предложениях, как ты обычно проводишь выходные."


async def check(model_key: str) -> None:
    try:
        provider = get_provider(model_key)
        text = await complete_with_retry(
            provider,
            system="Отвечай на русском языке, коротко и разговорно.",
            messages=[{"role": "user", "content": PROBE}],
            max_tokens=200,
        )
        print(f"\n[OK] {model_key}")
        print(f"     {text.strip()[:300]}")
    except Exception as exc:
        print(f"\n[FAIL] {model_key}")
        print(f"       {type(exc).__name__}: {str(exc)[:300]}")


async def main(models: list[str]) -> None:
    print(f"Проверка {len(models)} моделей\n" + "=" * 50)
    for key in models:
        await check(key)
    print("\n" + "=" * 50)


if __name__ == "__main__":
    enabled = list(settings.enabled_models())
    parser = argparse.ArgumentParser(description="Проверка доступности API-ключей")
    parser.add_argument("models", nargs="*", default=enabled)
    args = parser.parse_args()

    targets = args.models or enabled
    if not targets:
        raise SystemExit("Нет включённых моделей в config.yaml")
    asyncio.run(main(targets))
