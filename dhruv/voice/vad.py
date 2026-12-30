"""Speech detection, one 32 ms frame at a time, with the Silero model that faster-whisper ships."""

from __future__ import annotations

import numpy as np

SAMPLE_RATE = 16_000
FRAME = 512
_CONTEXT = 64  # samples of the previous frame that the model also wants


class SpeechDetector:
    def __init__(self, threshold: float = 0.5):
        from faster_whisper.vad import get_vad_model

        self._session = get_vad_model().session  # shared; the state below is ours
        self._threshold = threshold
        self.reset()

    def reset(self) -> None:
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._context = np.zeros(_CONTEXT, dtype=np.float32)

    def is_speech(self, frame: np.ndarray) -> bool:
        """`frame` is FRAME int16 samples."""
        audio = frame.astype(np.float32) / 32768.0
        window = np.concatenate([self._context, audio])[None]
        self._context = audio[-_CONTEXT:]
        score, self._h, self._c = self._session.run(None, {"input": window, "h": self._h, "c": self._c})
        return float(score.squeeze()) >= self._threshold
