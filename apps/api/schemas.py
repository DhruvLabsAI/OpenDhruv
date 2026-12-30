"""Request and response shapes of the API."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class FromObject(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LoginRequest(BaseModel):
    token: str = Field(max_length=500)


class ChatRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    conversation_id: str | None = None
    project: str = "default"
    person: str | None = None  # the id of a profile
    spoken: bool = False  # said aloud, for the activity log


class SourceRef(FromObject):
    text: str
    source_type: str
    source_id: str
    conversation_id: str
    timestamp: datetime
    relevance: float


class ChatResponse(BaseModel):
    conversation_id: str | None
    reply: str
    mood: str = "neutral"  # see MOODS in dhruv/agent/orchestrator.py
    provider: str
    model: str
    sources: list[SourceRef] = []
    tools_used: list[str] = []
    volume: str | None = None  # a change of the speaking volume; see dhruv/instant.py


class MessageOut(FromObject):
    id: str
    role: str
    content: str
    created_at: datetime


class ConversationOut(FromObject):
    id: str
    project: str
    title: str | None
    created_at: datetime
    updated_at: datetime


class ConversationDetailOut(ConversationOut):
    messages: list[MessageOut]


class EventOut(FromObject):
    day: str
    time: str
    title: str
    place: str


class ReminderIn(BaseModel):
    person: str | None = None
    text: str
    due_at: datetime


class ReminderOut(FromObject):
    id: str
    text: str
    due_at: datetime
    announced: bool
    personal: bool = False
    waiting_for: str | None = None  # the name of somebody else whose reminder is due; its text is left out


class ActivityEntry(BaseModel):
    at: datetime
    kind: str
    assistant: str | None
    spoken: bool
    ok: bool
    seconds: float | None
    detail: str | None
    text: str | None
    conversation_id: str | None


class ActivityTotals(BaseModel):
    since: datetime | None
    today: int
    week: int
    questions: int
    spoken: int
    failed: int
    answer_seconds: float | None


class ActivityOut(BaseModel):
    totals: ActivityTotals
    entries: list[ActivityEntry]


class SpeakRequest(BaseModel):
    person: str | None = None
    text: str = Field(min_length=1, max_length=20_000)


class StatusOut(BaseModel):
    provider: str | None
    provider_error: str | None
    model: str | None
    voice: str  # "loading" | "ready" | "unavailable"
    voice_error: str | None
    cpu_percent: float
    memory_used: int
    memory_total: int
    disk_used: int
    disk_total: int
    temperature: float | None
    battery_percent: float | None
    uptime_seconds: int
