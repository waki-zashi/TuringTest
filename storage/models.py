from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field


def utcnow() -> str:
    return datetime.utcnow().isoformat() + "Z"


class SessionStatus(str, Enum):
    CREATED = "CREATED"
    WAITING_FOR_HUMANS = "WAITING_FOR_HUMANS"
    BRIEFING = "BRIEFING"
    RUNNING = "RUNNING"
    AWAITING_VERDICT = "AWAITING_VERDICT"
    DEBRIEFING = "DEBRIEFING"
    COMPLETED = "COMPLETED"
    ABORTED = "ABORTED"
    TIMEOUT = "TIMEOUT"
    ERROR = "ERROR"
    PAUSED = "PAUSED"


class UserState(str, Enum):
    IDLE = "IDLE"
    CONSENT_PENDING = "CONSENT_PENDING"
    CHOOSING_ROLE = "CHOOSING_ROLE"
    READING_BRIEF = "READING_BRIEF"
    IN_QUEUE = "IN_QUEUE"
    P_WAITING_QUESTION = "P_WAITING_QUESTION"
    P_ANSWERING = "P_ANSWERING"
    P_WAITING_ROUND = "P_WAITING_ROUND"
    J_REVIEWING_ADVICE = "J_REVIEWING_ADVICE"
    J_COMPOSING_QUESTION = "J_COMPOSING_QUESTION"
    J_WAITING_ANSWERS = "J_WAITING_ANSWERS"
    J_REVIEWING_ANSWERS = "J_REVIEWING_ANSWERS"
    J_VERDICT = "J_VERDICT"
    J_CONFIDENCE = "J_CONFIDENCE"
    J_EXPLANATION = "J_EXPLANATION"
    DEBRIEF = "DEBRIEF"


class User(BaseModel):
    user_id: int
    username: Optional[str] = None
    display_name: Optional[str] = None
    created_at: str = Field(default_factory=utcnow)
    consent_given: bool = False
    consent_at: Optional[str] = None
    is_admin: bool = False
    state: UserState = UserState.IDLE
    current_session_id: Optional[str] = None
    current_role: Optional[Literal["participant", "judge"]] = None
    sessions_as_participant: list[str] = Field(default_factory=list)
    sessions_as_judge: list[str] = Field(default_factory=list)
    total_completed: int = 0
    total_aborted: int = 0
    last_active_at: str = Field(default_factory=utcnow)
    blocked_cells: list[str] = Field(default_factory=list)
    notify_on_open: bool = False


class AdvisorSpec(BaseModel):
    enabled: bool = False
    model: Optional[str] = None
    heuristic: Optional[str] = None


class JudgeSpec(BaseModel):
    kind: Literal["human", "ai"]
    user_id: Optional[int] = None
    model: Optional[str] = None
    heuristic: str = "neutral"
    advisor: AdvisorSpec = Field(default_factory=AdvisorSpec)


class ParticipantSpec(BaseModel):
    kind: Literal["human", "ai"]
    user_id: Optional[int] = None
    model: Optional[str] = None
    strategy: Optional[str] = None


class AnswerRecord(BaseModel):
    raw: str
    normalized: str
    spellchecked: Optional[str] = None
    typo_rate: Optional[float] = None
    ts_received: str = Field(default_factory=utcnow)
    latency_sec: Optional[float] = None
    char_count_raw: int = 0
    char_count_norm: int = 0
    low_effort: bool = False

    def delivered(self) -> str:
        return self.spellchecked if self.spellchecked is not None else self.normalized


class AdvisorOutput(BaseModel):
    suggested_questions: list[str] = Field(default_factory=list)
    analysis_prev_round: Optional[str] = None
    ts: str = Field(default_factory=utcnow)


class QuestionRecord(BaseModel):
    raw: str
    normalized: str
    ts: str = Field(default_factory=utcnow)
    source: Literal["own", "advisor_verbatim", "advisor_modified", "ai_generated"] = "own"


class Round(BaseModel):
    index: int
    question: Optional[QuestionRecord] = None
    advisor_output: Optional[AdvisorOutput] = None
    answers: dict[str, AnswerRecord] = Field(default_factory=dict)
    released_at: Optional[str] = None


class Verdict(BaseModel):
    choice: Optional[Literal["A", "B"]] = None
    correct: Optional[bool] = None
    confidence: Optional[int] = None
    explanation_raw: Optional[str] = None
    ts: Optional[str] = None


class AdvisorMetrics(BaseModel):
    rounds_with_suggestion: int = 0
    verbatim_used: int = 0
    modified_used: int = 0
    ignored: int = 0

    def uptake_rate(self) -> float:
        if self.rounds_with_suggestion == 0:
            return 0.0
        return (self.verbatim_used + self.modified_used) / self.rounds_with_suggestion


class Session(BaseModel):
    session_id: str
    cell_id: str
    experiment_type: Literal["E1", "E2", "E3"]
    status: SessionStatus = SessionStatus.CREATED
    spellcheck_enabled: bool = True
    created_at: str = Field(default_factory=utcnow)
    started_at: Optional[str] = None
    finished_at: Optional[str] = None

    judge: JudgeSpec
    participants: dict[str, ParticipantSpec] = Field(default_factory=dict)

    assignment_seed: int = 0
    human_slot: Optional[Literal["A", "B"]] = None

    rounds: list[Round] = Field(default_factory=list)
    verdict: Verdict = Field(default_factory=Verdict)
    advisor_metrics: AdvisorMetrics = Field(default_factory=AdvisorMetrics)

    errors: list[str] = Field(default_factory=list)
    abort_reason: Optional[str] = None

    def ai_slot(self) -> str:
        return "B" if self.human_slot == "A" else "A"

    def human_participant_id(self) -> Optional[int]:
        if self.human_slot is None:
            return None
        return self.participants[self.human_slot].user_id

    def current_round(self) -> Optional[Round]:
        return self.rounds[-1] if self.rounds else None

    def human_user_ids(self) -> list[int]:
        ids = []
        if self.judge.kind == "human" and self.judge.user_id:
            ids.append(self.judge.user_id)
        for p in self.participants.values():
            if p.kind == "human" and p.user_id:
                ids.append(p.user_id)
        return ids


class ConfigCell(BaseModel):
    cell_id: str
    experiment_type: Literal["E1", "E2", "E3"]
    judge_kind: Literal["human", "ai"]
    judge_model: Optional[str] = None
    judge_heuristic: str = "neutral"
    advisor_model: Optional[str] = None
    ai_participant_model: str
    ai_participant_strategy: str
    spellcheck_enabled: bool = True
    target_n: int = 10
    completed_n: int = 0
    failed_n: int = 0
    enabled: bool = True

    def is_open(self) -> bool:
        return self.enabled and self.completed_n < self.target_n

    def deficit(self) -> float:
        if self.target_n == 0:
            return 0.0
        return (self.target_n - self.completed_n) / self.target_n


class QueueEntry(BaseModel):
    user_id: int
    joined_at: str = Field(default_factory=utcnow)
    expires_at: Optional[str] = None


class ScheduledWindow(BaseModel):
    window_id: str
    starts_at: str
    target_cells: list[str] = Field(default_factory=list)
    invited: list[int] = Field(default_factory=list)
    confirmed: list[int] = Field(default_factory=list)
    status: Literal["OPEN", "CLOSED", "DONE"] = "OPEN"


class QueueState(BaseModel):
    judge_queue: list[QueueEntry] = Field(default_factory=list)
    participant_queue: list[QueueEntry] = Field(default_factory=list)
    scheduled_windows: list[ScheduledWindow] = Field(default_factory=list)
