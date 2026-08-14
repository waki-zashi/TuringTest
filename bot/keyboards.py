from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def kb_consent() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Согласен", callback_data="consent:yes")],
            [InlineKeyboardButton(text="Отказаться", callback_data="consent:no")],
        ]
    )


def kb_show_consent() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Условия участия", callback_data="consent:show")]
        ]
    )


def kb_role_select(available: list[str]) -> InlineKeyboardMarkup:
    rows = []
    if "participant" in available:
        rows.append(
            [InlineKeyboardButton(text="Быть участником", callback_data="role:participant")]
        )
    if "judge" in available:
        rows.append([InlineKeyboardButton(text="Быть судьёй", callback_data="role:judge")])
    rows.append([InlineKeyboardButton(text="Что это значит?", callback_data="role:help")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_ready() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Я прочитал, начинаем", callback_data="brief:ready")]
        ]
    )


def kb_notify() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Уведомить меня", callback_data="notify:on")]
        ]
    )


def kb_verdict() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Участник A", callback_data="verdict:choice:A"),
                InlineKeyboardButton(text="Участник B", callback_data="verdict:choice:B"),
            ]
        ]
    )


def kb_confidence() -> InlineKeyboardMarkup:
    labels = {
        1: "1 — совсем не уверен",
        2: "2",
        3: "3",
        4: "4",
        5: "5 — полностью уверен",
    }
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=labels[i], callback_data=f"verdict:conf:{i}")]
            for i in range(1, 6)
        ]
    )


def kb_confirm(action: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Да", callback_data=f"confirm:{action}:yes"),
                InlineKeyboardButton(text="Нет", callback_data=f"confirm:{action}:no"),
            ]
        ]
    )


def kb_window_confirm(window_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Буду", callback_data=f"window:yes:{window_id}")],
            [InlineKeyboardButton(text="Не смогу", callback_data=f"window:no:{window_id}")],
        ]
    )
