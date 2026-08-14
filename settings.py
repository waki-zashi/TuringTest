from __future__ import annotations

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel

load_dotenv()

ROOT = Path(__file__).parent
DATA_DIR = ROOT / "data"
SESSIONS_DIR = DATA_DIR / "sessions"
LOGS_DIR = ROOT / "logs"
EXPORT_DIR = ROOT / "export"
PROMPTS_DIR = ROOT / "llm" / "prompts"


class SessionSettings(BaseModel):
    rounds_total: int
    answer_min_chars: int
    answer_max_chars: int
    max_age_hours: int


class TimeoutSettings(BaseModel):
    participant_answer_min: int
    judge_question_min: int
    judge_verdict_min: int
    judge_explanation_min: int
    queue_wait_min: int
    briefing_min: int
    reminder_before_min: int


class LLMSettings(BaseModel):
    max_tokens: int
    temperature: float
    request_timeout_sec: int
    max_retries: int


class ModelSpec(BaseModel):
    provider: str
    model_id: str
    enabled: bool


class MatrixSettings(BaseModel):
    target_n_per_cell: int
    experiment_types: list[str]
    judge_heuristics: list[str]
    participant_strategies: list[str]
    spellcheck_variants: list[bool]
    judge_models: list[str]
    participant_models: list[str]


class NormalizationSettings(BaseModel):
    strip_markdown: bool
    unify_punctuation: bool
    collapse_whitespace: bool
    spellcheck_language: str


class Settings(BaseModel):
    session: SessionSettings
    timeouts: TimeoutSettings
    llm: LLMSettings
    models: dict[str, ModelSpec]
    matrix: MatrixSettings
    normalization: NormalizationSettings

    bot_token: str
    admin_ids: list[int]
    anonymization_salt: str
    api_keys: dict[str, str]

    def enabled_models(self) -> dict[str, ModelSpec]:
        return {k: v for k, v in self.models.items() if v.enabled}


def load_settings() -> Settings:
    with open(ROOT / "config.yaml", encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    admin_raw = os.getenv("ADMIN_USER_IDS", "")
    admin_ids = [int(x) for x in admin_raw.split(",") if x.strip()]

    return Settings(
        **raw,
        bot_token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
        admin_ids=admin_ids,
        anonymization_salt=os.getenv("ANONYMIZATION_SALT", "dev_salt"),
        api_keys={
            "google": os.getenv("GOOGLE_API_KEY", ""),
            "groq": os.getenv("GROQ_API_KEY", ""),
            "openrouter": os.getenv("OPENROUTER_API_KEY", ""),
            "gigachat": os.getenv("GIGACHAT_AUTH_KEY", ""),
        },
    )


def ensure_dirs() -> None:
    for d in (DATA_DIR, SESSIONS_DIR, LOGS_DIR, EXPORT_DIR):
        d.mkdir(parents=True, exist_ok=True)


settings = load_settings()
