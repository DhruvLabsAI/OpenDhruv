"""Google's Gemini voices: online and paid, but the most natural Hindi.

Only used when one of these voices is chosen in Settings. The text of each
reply then goes to Google, with `store` off.
"""

from __future__ import annotations

import base64

import httpx

API = "https://generativelanguage.googleapis.com/v1beta"
MODEL = "gemini-3.8-flash-tts"


class GeminiSpeechError(RuntimeError):
    pass


def check_key(key: str) -> None:
    _call("GET", "models", key, params={"pageSize": 1})


def synthesize(text: str, voice: str, key: str) -> bytes:
    """Returns WAV, or raw 24 kHz mono int16 samples."""
    answer = _call("POST", "interactions", key, json={
        "model": MODEL,
        "store": False,
        "input": [{"type": "user_input", "content": [{"type": "text", "text": text}]}],
        "response_format": {"type": "audio"},
        "generation_config": {"speech_config": [{"voice": voice}]},
    })  # fmt: skip
    for step in answer.get("steps", []):
        for part in step.get("content") or []:
            if part.get("type") == "audio" and part.get("data"):
                return base64.b64decode(part["data"])
    raise GeminiSpeechError("Google's voice sent no sound.")


def _call(method: str, path: str, key: str, **options) -> dict:
    try:
        response = httpx.request(method, f"{API}/{path}", headers={"x-goog-api-key": key}, timeout=30, **options)
    except httpx.HTTPError as e:
        raise GeminiSpeechError("Google's voice can't be reached.") from e
    if response.status_code in (400, 401, 403):
        raise GeminiSpeechError("Google does not accept the Gemini API key.")
    if response.status_code == 429:
        raise GeminiSpeechError("The limit for Google's voice has been reached.")
    if response.is_error:
        raise GeminiSpeechError(f"Google's voice failed ({response.status_code}).")
    return response.json()
