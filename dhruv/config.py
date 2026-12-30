"""Settings: starting values from the environment and .env, then the Settings screen (preferences.py)."""

from __future__ import annotations

from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[1]
MIN_TOKEN_LENGTH = 16


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(REPO_ROOT / ".env"), extra="ignore")

    # "auto" | "openjarvis" | "anthropic" | "openai" | "ollama"
    model_provider: str = "auto"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1"

    default_project: str = "default"
    db_path: str = str(REPO_ROOT / "data" / "database" / "dhruv.db")
    # Keeps chats in PostgreSQL instead, e.g. postgresql://jarvis:password@localhost:5432/jarvis.
    # settings.json stays in the folder of db_path.
    database_url: str = ""

    # Password for the web app. Empty = only this machine can connect.
    dhruv_access_token: str = ""
    allow_devices: bool = False  # listen on the network, not only this machine

    # Your task tracker (optional), e.g. http://localhost:8080. Empty = not connected.
    tracker_url: str = ""

    # Shown in the header, e.g. "Pune". Empty = no weather lookups.
    weather_city: str = ""
    weather_unit: str = "auto"  # Fahrenheit in the US, Celsius elsewhere

    stt_model: str = "base.en"
    assistant: str = "dhruv"  # or "jarvis"; see assistants.py
    dhruv_voice: str = "hm_omega"
    jarvis_voice: str = "bm_george"
    gemini_api_key: str = ""  # only for Google's voices
    tts_quality: str = "small"  # "full" sounds slightly better and takes about twice as long
    tts_speed: float = 1.0
    instant_commands: bool = False  # time, timers and volume without the AI; see instant.py
    voice_id: bool = False  # answer only voices it has learnt; see voice/speaker.py
    voice_guests: bool = False  # answer everyone for now, although voice_id is on
    face: str = "smiley"
    swag: str = "auto"  # what the smiley wears; "auto" follows the date
    plugins: list[str] = []  # plugins switched on, by folder name; see plugins.py
    models_dir: str = str(REPO_ROOT / "data" / "models")

    @field_validator("db_path", "models_dir")
    @classmethod
    def _from_repo_root(cls, value: str) -> str:
        """Relative paths mean the same thing whichever folder Dhruv is started from."""
        return str(REPO_ROOT / value)

    @field_validator("dhruv_access_token")
    @classmethod
    def _long_enough(cls, value: str) -> str:
        if value and len(value) < MIN_TOKEN_LENGTH:
            raise ValueError(f"DHRUV_ACCESS_TOKEN must be at least {MIN_TOKEN_LENGTH} characters")
        return value


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        from dhruv.preferences import load_into

        _settings = Settings()
        load_into(_settings)
    return _settings
