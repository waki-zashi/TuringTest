from __future__ import annotations

from storage.json_store import store


class SessionMemory:
    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        self.judge: list[dict] = []
        self.ai_participant: list[dict] = []
        self.advisor: list[dict] = []

    def append_question(self, question: str) -> None:
        self.judge.append({"role": "assistant", "content": question})
        self.ai_participant.append({"role": "user", "content": question})
        self.advisor.append({"role": "user", "content": f"Вопрос раунда: {question}"})

    def append_answers(self, slot_a: str, slot_b: str, ai_slot: str) -> None:
        pair = f"Участник A: {slot_a}\n\nУчастник B: {slot_b}"
        self.judge.append({"role": "user", "content": pair})
        self.advisor.append({"role": "user", "content": pair})
        own = slot_a if ai_slot == "A" else slot_b
        self.ai_participant.append({"role": "assistant", "content": own})

    def to_dict(self) -> dict:
        return {
            "judge": self.judge,
            "ai_participant": self.ai_participant,
            "advisor": self.advisor,
        }

    def persist(self) -> None:
        store.save_memory(self.session_id, self.to_dict())

    @classmethod
    def restore(cls, session_id: str) -> "SessionMemory":
        mem = cls(session_id)
        raw = store.load_memory(session_id)
        if raw:
            mem.judge = raw.get("judge", [])
            mem.ai_participant = raw.get("ai_participant", [])
            mem.advisor = raw.get("advisor", [])
        return mem


_registry: dict[str, SessionMemory] = {}


def get_memory(session_id: str) -> SessionMemory:
    if session_id not in _registry:
        _registry[session_id] = SessionMemory.restore(session_id)
    return _registry[session_id]


def drop_memory(session_id: str) -> None:
    _registry.pop(session_id, None)
