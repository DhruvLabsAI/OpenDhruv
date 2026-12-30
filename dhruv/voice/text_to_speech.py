"""Offline text-to-speech with Kokoro, through ONNX Runtime (no GPU or PyTorch needed)."""

from __future__ import annotations

import io
import logging
import re
import threading
import wave
from pathlib import Path

import numpy as np

from dhruv.voice.download import fetch

logger = logging.getLogger(__name__)

_RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1"
_VOICES = ("voices-v1.0.bin", "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d")
_MODELS = {
    "full": ("kokoro-v1.0.onnx", "beb0d1848dee9a49da392cc3df26958d46cfa35d321edf434f52949153f0df3a"),
    "small": ("kokoro-v1.0.int8.onnx", "ae315a79b623f244700e4afb9246c46a26066782e049ba174bf3ba433970ee9c"),
}


_DEVANAGARI = re.compile(r"[\u0900-\u097f]")


class TextToSpeechError(RuntimeError):
    pass


def speakable(markdown: str) -> str:
    """Drop markdown symbols and links so they are not read aloud."""
    text = re.sub(r"```.*?(```|\Z)", " (code shown on screen) ", markdown, flags=re.DOTALL)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"^\s*\|?[\s:|-]*-{3,}[\s:|-]*$", "", text, flags=re.MULTILINE)  # rules, table dividers
    text = re.sub(r"^\s*(#{1,6}|[-*+]|>)\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"\*\*|__|`", "", text)
    text = re.sub(r"(?<!\w)\*(\S[^*\n]*)\*(?!\w)", r"\1", text)
    text = re.sub(r"^\s*\||\|\s*$", "", text, flags=re.MULTILINE)
    return text.replace("|", ",").strip()


class KokoroTTS:
    """Turns text into WAV audio. The model is downloaded on first use."""

    def __init__(self, quality: str, models_dir: str | Path):
        try:
            from kokoro_onnx import Kokoro
        except ImportError as e:
            raise TextToSpeechError("kokoro-onnx is not installed") from e
        if quality not in _MODELS:
            raise TextToSpeechError(f"TTS_QUALITY must be one of: {', '.join(_MODELS)}")
        folder = Path(models_dir) / "kokoro"
        try:
            voices = fetch(_RELEASE, folder, *_VOICES)
            self._kokoro = Kokoro(str(fetch(_RELEASE, folder, *_MODELS[quality])), str(voices))
            if quality == "small" and not _makes_sound(self._kokoro):
                logger.warning("The fast voice model doesn't work on this processor; using the full one")
                self._kokoro = Kokoro(str(fetch(_RELEASE, folder, *_MODELS["full"])), str(voices))
        except TextToSpeechError:
            raise
        except Exception as e:
            raise TextToSpeechError(f"Could not load Kokoro: {e}") from e
        self._lock = threading.Lock()

    def synthesize(self, text: str, voice: str = "bm_george", speed: float = 1.0) -> bytes:
        text = speakable(text)
        if not re.search(r"\w", text):  # nothing to say in e.g. "---" or an emoji
            return to_wav(bytes(4800))
        if _DEVANAGARI.search(text):
            language, text = "hi", text.replace("Dhruv", "ध्रुव")
        else:
            language = "en-us" if voice.startswith("a") else "en-gb"
            text = re.sub(r"\bDhruv\b", "Droov", text, flags=re.IGNORECASE)  # or it is spelled out
        with self._lock:
            sounds = self._kokoro.tokenizer.phonemize(text, language)
            # English words in Hindi come as "(en)laptop(hi)", and the marks would be read aloud.
            sounds = re.sub(r"\([a-z-]+\)", "", sounds)
            if not sounds.strip():
                return to_wav(bytes(4800))
            samples, _ = self._kokoro.create(sounds, voice=voice, speed=speed, is_phonemes=True)
        return to_wav((samples.clip(-1, 1) * 32767).astype("<i2").tobytes())


def to_wav(samples: bytes) -> bytes:
    """Wrap 24 kHz mono int16 samples."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24_000)
        wav.writeframes(samples)
    return buffer.getvalue()


def _makes_sound(kokoro) -> bool:
    """On some processors, such as Apple's M1, the small model only returns NaN."""
    try:
        samples, _ = kokoro.create("həlˈoʊ", voice="bm_george", is_phonemes=True, trim=False)
    except ValueError:  # Kokoro found nothing in it
        return False
    return bool(np.isfinite(samples).all() and np.abs(samples).max() > 0.01)
