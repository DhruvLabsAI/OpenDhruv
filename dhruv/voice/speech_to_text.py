"""Offline speech-to-text with Whisper (faster-whisper)."""

from __future__ import annotations

import re
import threading
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from dhruv.assistants import Assistant

# The smaller models can't write Hindi. The English one stays loaded for the wake phrase and English.
HINDI_MODEL = "small"
_HINDI_CUE = "नमस्ते, आप कैसे हैं?"  # without it some letters come out in Urdu script
_HINDI_WAKE = re.compile(r"\W*(?:हे|हेय|है|हाय|अरे|सुनो|नमस्ते|hey|he|hi)\W+(?:[धदड]\S*|d\w+)\W*", re.IGNORECASE)


class SpeechToTextError(RuntimeError):
    pass


class Ears:
    """Understands the languages of the assistants in use. Audio is 16 kHz mono float32."""

    def __init__(self, assistants: Sequence[Assistant], model: str, models_dir: str | Path):
        try:
            from faster_whisper import WhisperModel
        except ImportError as e:
            raise SpeechToTextError("faster-whisper is not installed") from e

        def load(name: str):
            options = {"device": "cpu", "compute_type": "int8", "download_root": str(Path(models_dir) / "whisper")}
            try:
                # Otherwise it asks huggingface.co at every start whether the model has changed.
                return WhisperModel(name, local_files_only=True, **options)
            except Exception:  # noqa: BLE001 - not downloaded yet, or not completely
                return WhisperModel(name, **options)

        self.assistants = tuple(assistants)
        self._lock = threading.Lock()
        try:
            self._english = load(model)
            self._hindi = load(HINDI_MODEL) if any(a.language == "hi" for a in assistants) else None
        except Exception as e:
            raise SpeechToTextError(f"Could not load Whisper: {e}") from e

    def wake_phrase(self, audio: np.ndarray) -> tuple[str, re.Match | None]:
        """What was said, and the match if it starts with "Hey <name>"."""
        with self._lock:
            text = self._text(self._english, audio)
        return text, next((m for a in self.assistants if (m := a.wake.match(text))), None)

    def question(self, audio: np.ndarray, addressed: bool = False, hindi: bool = True) -> str:
        """`addressed`: it starts with the wake phrase, which is left out. `hindi`: it may be in Hindi."""
        with self._lock:
            if hindi and self._hindi and self._sounds_hindi(audio):
                text = self._text(self._hindi, audio, language="hi", initial_prompt=_HINDI_CUE)
                return _HINDI_WAKE.sub("", text, count=1) if addressed else text
            text = self._text(self._english, audio)
            match = next((m for a in self.assistants if (m := a.wake.match(text))), None) if addressed else None
            return text[match.end() :] if match else text

    def _sounds_hindi(self, audio: np.ndarray) -> bool:
        chances = dict(self._hindi.detect_language(audio)[2])
        return max(chances["hi"], chances["ur"]) >= chances["en"]  # spoken, Hindi and Urdu are close

    @staticmethod
    def _text(model, audio: np.ndarray, language: str = "en", **options) -> str:
        segments, _ = model.transcribe(audio, language=language, vad_filter=True, **options)
        return " ".join(segment.text.strip() for segment in segments).strip()
