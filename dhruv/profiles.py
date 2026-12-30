"""The people at home, each with their own language, voice, face, manner, briefing, chats and reminders.

Who is asking comes from Voice ID, or from the picker on the home page. If neither says, `None` stands for
"Shared": only what belongs to everyone. This keeps things apart, but it is no lock between people: anyone who
can open the page can choose anyone in the picker.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from contextvars import ContextVar
from pathlib import Path
from typing import Annotated, Literal, get_args

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from dhruv.assistants import ASSISTANTS, Assistant
from dhruv.config import Settings
from dhruv.preferences import VOICES, Preferences

SHARED = "default"  # the project of chats that belong to everyone; also of all chats from before profiles
_PRIVATE = "person:"
# Whose question is being answered, for the tools that the model uses.
asking: ContextVar[str | None] = ContextVar("asking", default=None)

_FACES = get_args(Preferences.model_fields["face"].annotation)
_SWAGS = get_args(Preferences.model_fields["swag"].annotation)


def _one_of(allowed) -> AfterValidator:
    def check(value: str) -> str:
        if value and value not in allowed:
            raise ValueError("unknown choice")
        return value

    return AfterValidator(check)


class ProfileError(ValueError):
    """The message is shown to the user."""


class ProfileChanges(BaseModel):
    """Empty means: as on the Settings screen."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field("", min_length=1, max_length=40)
    assistant: Literal["", "dhruv", "jarvis"] = ""
    dhruv_voice: Annotated[str, _one_of({v["id"] for v in VOICES["dhruv"]})] = ""
    jarvis_voice: Annotated[str, _one_of({v["id"] for v in VOICES["jarvis"]})] = ""
    face: Annotated[str, _one_of(_FACES)] = ""
    swag: Annotated[str, _one_of(_SWAGS)] = ""
    personality: str = Field("", max_length=600)
    briefing: str = Field("", max_length=600)
    tracker_name: str = Field("", max_length=40)  # if it differs from the name
    google: bool = False  # may hear the connected Google calendar and email


class Profile(ProfileChanges):
    id: str

    @property
    def project(self) -> str:
        return _PRIVATE + self.id


def is_private(project: str) -> bool:
    return project.startswith(_PRIVATE)


def visible_to(profile: Profile | None) -> list[str]:
    """The projects of the chats this person may see."""
    return [profile.project, SHARED] if profile else [SHARED]


class Profiles:
    """In profiles.json, beside the settings."""

    def __init__(self, folder: Path):
        self._file = folder / "profiles.json"
        self._lock = threading.Lock()
        saved = json.loads(self._file.read_text("utf-8")) if self._file.exists() else []
        self._all = [Profile.model_validate(p) for p in saved]

    def all(self) -> list[Profile]:
        return list(self._all)

    def get(self, person_id: str | None) -> Profile | None:
        return next((p for p in self._all if p.id == person_id), None) if person_id else None

    def named(self, name: str) -> Profile | None:
        wanted = " ".join(name.split()).casefold()
        return next((p for p in self._all if p.name.casefold() == wanted), None)

    def viewer(self, person_id: str | None) -> str | None:
        """Whose entries of the activity tracker to use; see Tracker."""
        if not self._all:
            return None
        profile = self.get(person_id)
        return (profile.tracker_name or profile.name) if profile else ""

    def add(self, changes: ProfileChanges, person_id: str | None = None) -> Profile:
        with self._lock:
            name = " ".join(changes.name.split())
            if not name:
                raise ProfileError("Enter a name first.")
            if self.named(name):
                raise ProfileError(f"{name} already has a profile.")
            values = changes.model_dump() | {"name": name, "id": person_id or uuid.uuid4().hex}
            profile = Profile.model_validate(values)
            self._save([*self._all, profile])
            return profile

    def change(self, person_id: str, changes: ProfileChanges) -> Profile | None:
        with self._lock:
            old = self.get(person_id)
            if old is None:
                return None
            values = changes.model_dump(exclude_unset=True)
            if "name" in values:
                values["name"] = " ".join(values["name"].split())
                if (other := self.named(values["name"])) and other.id != person_id:
                    raise ProfileError(f"{other.name} already has a profile.")
            new = old.model_copy(update=values)
            self._save([new if p.id == person_id else p for p in self._all])
            return new

    def remove(self, person_id: str) -> None:
        with self._lock:
            self._save([p for p in self._all if p.id != person_id])

    def _save(self, profiles: list[Profile]) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        partial = self._file.with_suffix(".part")
        # Says things about people, so only this user may read it.
        with open(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
            json.dump([p.model_dump() for p in profiles], out, ensure_ascii=False, indent=2)
        partial.replace(self._file)
        self._all = profiles


def assistant_for(settings: Settings, profile: Profile | None) -> Assistant:
    return ASSISTANTS[(profile and profile.assistant) or settings.assistant]


def assistants_in_use(settings: Settings, profiles: Profiles) -> list[Assistant]:
    """The one on the Settings screen first."""
    ids = dict.fromkeys([settings.assistant, *(p.assistant for p in profiles.all() if p.assistant)])
    return [ASSISTANTS[i] for i in ids]


def about(profile: Profile | None, everyone: list[Profile]) -> str:
    """For the language model: who it is talking to."""
    if profile is None:
        if not everyone:
            return ""
        return (
            f"Several people use you: {', '.join(p.name for p in everyone)}. You don't know who is speaking now, so "
            "you only see what they share. If the answer depends on who it is, such as their own reminders or "
            "earlier chats, ask who is speaking and say that they can choose their name on the home page."
        )
    text = f"You are talking to {profile.name}. Use the name now and then, not in every reply."
    if profile.personality:
        text += f" How {profile.name} wants you to be: {profile.personality}"
    return text
