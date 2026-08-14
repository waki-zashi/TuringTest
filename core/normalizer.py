from __future__ import annotations

import re
from typing import Optional

from spellchecker import SpellChecker

from settings import settings

MD_PATTERNS = [
    (re.compile(r"\*\*(.+?)\*\*", re.S), r"\1"),
    (re.compile(r"\*(.+?)\*", re.S), r"\1"),
    (re.compile(r"__(.+?)__", re.S), r"\1"),
    (re.compile(r"^#{1,6}\s*", re.M), ""),
    (re.compile(r"^\s*[-*\u2022]\s+", re.M), ""),
    (re.compile(r"^\s*\d+[.)]\s+", re.M), ""),
    (re.compile(r"`{1,3}"), ""),
    (re.compile(r"^\s*>\s?", re.M), ""),
]

CHAR_MAP = {
    "\u2014": "-",
    "\u2013": "-",
    "\u2212": "-",
    "\u00ab": '"',
    "\u00bb": '"',
    "\u201c": '"',
    "\u201d": '"',
    "\u2018": "'",
    "\u2019": "'",
    "\u201e": '"',
    "\u2026": "...",
    "\u00a0": " ",
    "\u200b": "",
}

WORD_RE = re.compile(r"[а-яёА-ЯЁa-zA-Z]+")

_checker: Optional[SpellChecker] = None


def _get_checker() -> SpellChecker:
    global _checker
    if _checker is None:
        _checker = SpellChecker(language=settings.normalization.spellcheck_language)
    return _checker


def normalize(text: str) -> str:
    if settings.normalization.strip_markdown:
        for pattern, repl in MD_PATTERNS:
            text = pattern.sub(repl, text)

    if settings.normalization.unify_punctuation:
        for src, dst in CHAR_MAP.items():
            text = text.replace(src, dst)
        text = re.sub(r"\s+([,.!?;:])", r"\1", text)
        text = re.sub(r"([!?])\1{1,}", r"\1", text)
        text = re.sub(r"\.{4,}", "...", text)

    if settings.normalization.collapse_whitespace:
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{2,}", "\n", text)

    return text.strip()


def typo_rate(text: str) -> float:
    words = WORD_RE.findall(text.lower())
    if not words:
        return 0.0
    unknown = _get_checker().unknown(words)
    return len(unknown) / len(words)


def spellcheck(text: str) -> str:
    checker = _get_checker()

    def fix(match: re.Match) -> str:
        word = match.group(0)
        if word.lower() in checker:
            return word
        correction = checker.correction(word.lower())
        if correction is None:
            return word
        if word[0].isupper():
            return correction.capitalize()
        return correction

    return WORD_RE.sub(fix, text)


def validate_answer(text: str) -> tuple[bool, Optional[str]]:
    stripped = text.strip()
    if len(stripped) < settings.session.answer_min_chars:
        return False, "TOO_SHORT"
    if len(stripped) > settings.session.answer_max_chars:
        return False, "TOO_LONG"
    return True, None


def truncate_at_sentence(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    for sep in (". ", "! ", "? ", "\n"):
        idx = cut.rfind(sep)
        if idx > limit * 0.5:
            return cut[: idx + 1].strip()
    return cut.strip()


AI_DISCLOSURE_MARKERS = [
    "как языковая модель",
    "я языковая модель",
    "я искусственный интеллект",
    "я нейросеть",
    "я не человек",
    "я ии",
    "as an ai",
    "as a language model",
    "i am an ai",
]


def contains_ai_disclosure(text: str) -> bool:
    low = text.lower()
    return any(marker in low for marker in AI_DISCLOSURE_MARKERS)
