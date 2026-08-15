from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.memory import SessionMemory
from core.normalizer import normalize, spellcheck, typo_rate
from llm import agents
from settings import settings

SEP = "=" * 64


def ask(prompt: str) -> str:
    print(f"\n{prompt}")
    return input("> ").strip()


async def run(rounds: int, judge_model: str, ai_model: str,
              heuristic: str, strategy: str, auto_human: bool) -> None:
    seed = random.randint(1, 10**6)
    rng = random.Random(seed)
    human_slot = rng.choice(["A", "B"])
    ai_slot = "B" if human_slot == "A" else "A"

    print(SEP)
    print("DRY RUN — режим E3 (ИИ-судья)")
    print(f"Судья:        {judge_model} / эвристика {heuristic}")
    print(f"ИИ-участник:  {ai_model} / стратегия {strategy}")
    print(f"Раундов:      {rounds}")
    print(f"Вы участник:  {human_slot}   (ИИ участник {ai_slot})")
    print(SEP)

    memory = SessionMemory("dry_run")
    transcript = []

    for index in range(1, rounds + 1):
        print(f"\n{SEP}\nРАУНД {index}\n{SEP}")

        print("Судья формулирует вопрос...")
        question = await agents.judge_next_question(memory, judge_model, heuristic)
        print(f"\nВОПРОС: {question}")
        memory.append_question(question)

        if auto_human:
            human_raw = f"Не знаю даже, надо подумать. Раунд {index}."
            print(f"\n[авто-ответ] {human_raw}")
        else:
            human_raw = ask("Ваш ответ:")

        print("\nИИ-участник отвечает...")
        ai_raw = await agents.participant_answer(memory, ai_model, strategy)

        human_norm = normalize(human_raw)
        ai_norm = normalize(ai_raw)
        rate = typo_rate(human_norm)
        human_out = spellcheck(human_norm)
        ai_out = spellcheck(ai_norm)

        answers = {human_slot: human_out, ai_slot: ai_out}
        print(f"\n--- Судья видит ---")
        print(f"Участник A: {answers['A']}")
        print(f"Участник B: {answers['B']}")
        print(f"\n[typo_rate вашего ответа: {rate:.3f}]")

        memory.append_answers(answers["A"], answers["B"], ai_slot)
        transcript.append(
            {
                "round": index,
                "question": question,
                "human_raw": human_raw,
                "human_normalized": human_norm,
                "human_spellchecked": human_out,
                "typo_rate": rate,
                "ai_raw": ai_raw,
                "ai_normalized": ai_norm,
            }
        )

    print(f"\n{SEP}\nСудья выносит вердикт...\n{SEP}")
    verdict = await agents.judge_verdict(memory, judge_model, heuristic)

    choice = verdict.get("choice")
    correct = choice == human_slot
    print(f"\nВыбор судьи:  Участник {choice}")
    print(f"Человек был:  Участник {human_slot}")
    print(f"Уверенность:  {verdict.get('confidence')}")
    print(f"Результат:    {'УГАДАЛ' if correct else 'ОШИБСЯ'}")
    print(f"\nОбоснование:\n{verdict.get('explanation')}")

    out = Path(__file__).parent.parent / "export" / "dry_run.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "seed": seed,
                "human_slot": human_slot,
                "judge_model": judge_model,
                "ai_model": ai_model,
                "heuristic": heuristic,
                "strategy": strategy,
                "rounds": transcript,
                "verdict": verdict,
                "correct": correct,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\nЛог сохранён: {out}")


def main() -> None:
    enabled = list(settings.enabled_models())
    if not enabled:
        raise SystemExit("Нет включённых моделей в config.yaml")

    parser = argparse.ArgumentParser(description="Консольный прогон сессии без Telegram")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--judge", default=enabled[0], choices=enabled)
    parser.add_argument("--ai", default=enabled[-1], choices=enabled)
    parser.add_argument(
        "--heuristic", default="neutral",
        choices=["neutral", "embodied", "emotion_skeptic"],
    )
    parser.add_argument(
        "--strategy", default="neutral",
        choices=["neutral", "chaos", "emotional"],
    )
    parser.add_argument("--auto", action="store_true",
                        help="Отвечать за человека автоматически (проверка API без ввода)")
    args = parser.parse_args()

    asyncio.run(
        run(args.rounds, args.judge, args.ai, args.heuristic, args.strategy, args.auto)
    )


if __name__ == "__main__":
    main()
