"""What can be changed on the Settings screen.

Everything is kept in one file, settings.json beside the database. Values in
it win over .env, which only provides starting values.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from dhruv.config import MIN_TOKEN_LENGTH, Settings

# Kokoro's voices by accent. Names start with the accent and "m" or "f".
_KOKORO = {
    "Indian": "hm_omega hm_psi hf_alpha hf_beta",
    "British": "bm_george bm_daniel bm_fable bm_lewis bf_emma bf_alice bf_isabella bf_lily",
    "American": "am_michael am_adam am_echo am_eric am_fenrir am_liam am_onyx am_puck af_heart af_alloy af_aoede "
    "af_bella af_jessica af_kore af_nicole af_nova af_river af_sarah af_sky",
}
GEMINI = "gemini:"  # these voices go to Google; see voice/gemini_speech.py
_GEMINI = [("Gacrux", "Gacrux"), ("hi-in-training-7", "Devotional narrator")]


def _voices(*accents: str) -> list[dict]:
    offline = [
        {"id": v, "group": accent, "label": f"{v[3:].title()}, {'man' if v[1] == 'm' else 'woman'}"}
        for accent in accents
        for v in _KOKORO[accent].split()
    ]
    online = [{"id": GEMINI + v, "group": "Google Gemini (online, paid)", "label": label} for v, label in _GEMINI]
    return offline + online


# Only the Indian voices can speak Hindi.
VOICES = {"dhruv": _voices("Indian"), "jarvis": _voices("British", "American", "Indian")}


def _voice_of(assistant: str):
    def check(value: str) -> str:
        if value not in {v["id"] for v in VOICES[assistant]}:
            raise ValueError("unknown voice")
        return value

    return AfterValidator(check)


SECRETS = {"anthropic_api_key", "gemini_api_key", "openai_api_key", "dhruv_access_token"}
MODEL_FIELDS = {
    "model_provider", "anthropic_api_key", "anthropic_model", "openai_api_key", "openai_model",
    "ollama_base_url", "ollama_model",
    "tracker_url",  # its tools belong to the model
    "plugins",  # so do theirs
}  # fmt: skip
SPEECH_MODEL_FIELDS = {"assistant", "tts_quality", "stt_model"}  # these need a model to be loaded


class Preferences(BaseModel):
    """Any subset of the settings. Names match `Settings`."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    assistant: Literal["dhruv", "jarvis"] = "dhruv"
    dhruv_voice: Annotated[str, _voice_of("dhruv")] = ""
    jarvis_voice: Annotated[str, _voice_of("jarvis")] = ""
    gemini_api_key: str = Field("", max_length=300)
    tts_speed: float = Field(1.0, ge=0.7, le=1.4)
    tts_quality: Literal["small", "full"] = "small"
    stt_model: Literal["tiny.en", "base.en", "small.en"] = "base.en"
    instant_commands: bool = False
    voice_id: bool = False
    voice_guests: bool = False
    face: Literal["orb", "smiley", "robot", "pulse", "cat", "owl", "astronaut", "eyes"] = "smiley"
    swag: Literal[
        "auto", "none", "christmas", "newyear", "winter", "valentine", "holi", "spring", "summer", "autumn",
        "halloween", "diwali", "tophat", "goldcrown", "stripes", "yearband",
    ] = "auto"  # fmt: skip
    model_provider: Literal["auto", "openjarvis", "anthropic", "openai", "ollama"] = "auto"
    anthropic_api_key: str = Field("", max_length=300)
    anthropic_model: str = Field("", min_length=1, max_length=100)
    openai_api_key: str = Field("", max_length=300)
    openai_model: str = Field("", min_length=1, max_length=100)
    ollama_base_url: str = Field("", pattern=r"^https?://\S+$", max_length=300)
    ollama_model: str = Field("", min_length=1, max_length=100)
    tracker_url: str = Field("", pattern=r"^(https?://[^\s/]+/?)?$", max_length=300)
    weather_city: str = Field("", max_length=100)
    weather_unit: Literal["auto", "celsius", "fahrenheit"] = "auto"
    dhruv_access_token: str = Field("", max_length=300)
    allow_devices: bool = False
    plugins: list[Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,40}$")]] = Field([], max_length=50)

    @field_validator("swag", mode="before")
    @classmethod
    def _was_a_switch(cls, value):
        return {True: "auto", False: "none"}.get(value, value) if isinstance(value, bool) else value

    @field_validator("dhruv_access_token")
    @classmethod
    def _long_enough(cls, value: str) -> str:
        if value and len(value) < MIN_TOKEN_LENGTH:
            raise ValueError(f"use at least {MIN_TOKEN_LENGTH} characters")
        return value


def file_for(settings: Settings) -> Path:
    return Path(settings.db_path).parent / "settings.json"


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def load_into(settings: Settings) -> None:
    saved = Preferences.model_validate(_read(file_for(settings)))
    for name in saved.model_fields_set:
        setattr(settings, name, getattr(saved, name))


def save(settings: Settings, changes: dict) -> None:
    path = file_for(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".part")
    # Holds API keys, so only this user may read it.
    with open(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
        json.dump(_read(path) | changes, out, indent=2)
    partial.replace(path)
    for name, value in changes.items():
        setattr(settings, name, value)
