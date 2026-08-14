from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Optional

from filelock import FileLock

from settings import DATA_DIR, SESSIONS_DIR, ensure_dirs
from storage.models import (
    ConfigCell,
    QueueState,
    Session,
    SessionStatus,
    User,
)


class JsonStore:
    def __init__(self) -> None:
        ensure_dirs()
        self.users_path = DATA_DIR / "users.json"
        self.queue_path = DATA_DIR / "queue.json"
        self.matrix_path = DATA_DIR / "config_matrix.json"
        self.counter_path = DATA_DIR / "counter.json"

    @staticmethod
    def _atomic_write(path: Path, payload: dict | list) -> None:
        lock = FileLock(str(path) + ".lock")
        with lock:
            fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(payload, f, ensure_ascii=False, indent=2)
                os.replace(tmp, path)
            except Exception:
                if os.path.exists(tmp):
                    os.unlink(tmp)
                raise

    @staticmethod
    def _read(path: Path, default):
        if not path.exists():
            return default
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def get_user(self, user_id: int) -> Optional[User]:
        data = self._read(self.users_path, {})
        raw = data.get(str(user_id))
        return User(**raw) if raw else None

    def save_user(self, user: User) -> None:
        data = self._read(self.users_path, {})
        data[str(user.user_id)] = user.model_dump(mode="json")
        self._atomic_write(self.users_path, data)

    def all_users(self) -> list[User]:
        data = self._read(self.users_path, {})
        return [User(**v) for v in data.values()]

    def delete_user(self, user_id: int) -> None:
        data = self._read(self.users_path, {})
        data.pop(str(user_id), None)
        self._atomic_write(self.users_path, data)

    def next_session_id(self) -> str:
        data = self._read(self.counter_path, {"session": 0})
        data["session"] += 1
        self._atomic_write(self.counter_path, data)
        return f"s_{data['session']:04d}"

    def session_path(self, session_id: str) -> Path:
        return SESSIONS_DIR / f"{session_id}.json"

    def memory_path(self, session_id: str) -> Path:
        return SESSIONS_DIR / f"{session_id}_memory.json"

    def get_session(self, session_id: str) -> Optional[Session]:
        raw = self._read(self.session_path(session_id), None)
        return Session(**raw) if raw else None

    def save_session(self, session: Session) -> None:
        self._atomic_write(
            self.session_path(session.session_id), session.model_dump(mode="json")
        )

    def all_sessions(self) -> list[Session]:
        out = []
        for p in sorted(SESSIONS_DIR.glob("s_*.json")):
            if p.name.endswith("_memory.json"):
                continue
            raw = self._read(p, None)
            if raw:
                out.append(Session(**raw))
        return out

    def active_sessions(self) -> list[Session]:
        live = {
            SessionStatus.WAITING_FOR_HUMANS,
            SessionStatus.BRIEFING,
            SessionStatus.RUNNING,
            SessionStatus.AWAITING_VERDICT,
            SessionStatus.PAUSED,
        }
        return [s for s in self.all_sessions() if s.status in live]

    def save_memory(self, session_id: str, payload: dict) -> None:
        self._atomic_write(self.memory_path(session_id), payload)

    def load_memory(self, session_id: str) -> Optional[dict]:
        return self._read(self.memory_path(session_id), None)

    def get_queue(self) -> QueueState:
        raw = self._read(self.queue_path, None)
        return QueueState(**raw) if raw else QueueState()

    def save_queue(self, queue: QueueState) -> None:
        self._atomic_write(self.queue_path, queue.model_dump(mode="json"))

    def get_matrix(self) -> list[ConfigCell]:
        raw = self._read(self.matrix_path, None)
        if not raw:
            return []
        return [ConfigCell(**c) for c in raw["cells"]]

    def save_matrix(self, cells: list[ConfigCell]) -> None:
        payload = {"version": 1, "cells": [c.model_dump(mode="json") for c in cells]}
        self._atomic_write(self.matrix_path, payload)


store = JsonStore()
