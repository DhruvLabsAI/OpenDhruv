"""Tells voices apart, on this computer.

A voice becomes 256 numbers; two recordings of one person point the same way.
The model is WeSpeaker's ResNet34-LM (https://github.com/wenet-e2e/wespeaker),
trained on VoxCeleb and licensed CC BY 4.0. It is downloaded once, when Voice
ID is first used.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np

from dhruv.voice.download import fetch
from dhruv.voice.vad import SAMPLE_RATE

MODEL_URL = (
    "https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM/resolve/"
    "f0c48c298fd835726c27956a5d617bad7115627e"
)
MODEL_FILE = "voxceleb_resnet34_LM.onnx"
MODEL_SHA256 = "7bb2f06e9df17cdf1ef14ee8a15ab08ed28e8d0ef5054ee135741560df2ec068"

# How alike two recordings must be, from tests with 26 people. Different people score about 0.1, one
# person 0.6 to 0.8. Short phrases say less about a voice, so they get more leeway.
FIRST_LOOK = 0.30  # at "Hey Jarvis": only turns away voices that are clearly someone else's
SHORT, LONG = 0.35, 0.42  # for the whole sentence, below and above 1.5 seconds of speech
SAME_PERSON = 0.45  # between the sentences somebody reads to be learnt
SAMPLES = 3
ENOUGH = 1.5  # seconds of speech

_WINDOW, _STEP, _FFT, _BANDS = 400, 160, 512, 80  # 25 ms, every 10 ms


@cache
def _mel_filters() -> np.ndarray:
    """Kaldi's triangles between 20 Hz and 8 kHz, which the model was trained with."""
    mel = lambda hz: 1127.0 * np.log1p(np.asarray(hz) / 700.0)
    edges = np.linspace(mel(20.0), mel(SAMPLE_RATE / 2), _BANDS + 2)
    bins = mel(np.arange(_FFT // 2) * SAMPLE_RATE / _FFT)
    left, centre, right = edges[:-2, None], edges[1:-1, None], edges[2:, None]
    return np.maximum(0, np.minimum((bins - left) / (centre - left), (right - bins) / (right - centre)))


def features(audio: np.ndarray) -> np.ndarray:
    """Log mel energies, as Kaldi's fbank computes them. `audio` is float, -1 to 1."""
    samples = audio.astype(np.float64) * 32768
    frames = np.lib.stride_tricks.sliding_window_view(samples, _WINDOW)[::_STEP]
    frames = frames - frames.mean(axis=1, keepdims=True)
    frames = np.concatenate([frames[:, :1] * 0.03, frames[:, 1:] - 0.97 * frames[:, :-1]], axis=1)
    frames *= np.hamming(_WINDOW)
    power = np.abs(np.fft.rfft(frames, _FFT))[:, :-1] ** 2
    logs = np.log(np.maximum(power @ _mel_filters().T, np.finfo(np.float32).eps))
    return (logs - logs.mean(axis=0)).astype(np.float32)


class SpeakerModel:
    def __init__(self, folder: Path):
        import onnxruntime

        path = fetch(MODEL_URL, folder, MODEL_FILE, MODEL_SHA256)
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 2
        self._session = onnxruntime.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
        self._input = self._session.get_inputs()[0].name

    def voiceprint(self, audio: np.ndarray) -> np.ndarray:
        """A vector of length 1. `audio` is 16 kHz mono float with the silence left out."""
        vector = self._session.run(None, {self._input: features(audio)[None]})[0][0]
        return vector / np.linalg.norm(vector)


class LearningError(ValueError):
    """The message is shown to the user."""


@dataclass(frozen=True)
class Person:
    id: str
    name: str
    voice: np.ndarray


class People:
    """The voices it knows, in voices.json beside the settings. Recordings are never kept, only the numbers."""

    def __init__(self, folder: Path, models_dir: Path):
        self._file = folder / "voices.json"
        self._models_dir = models_dir
        self._model: SpeakerModel | None = None
        self._lock = threading.Lock()
        saved = json.loads(self._file.read_text("utf-8")) if self._file.exists() else []
        self._people = [Person(p["id"], p["name"], np.array(p["voice"], np.float32)) for p in saved]

    def all(self) -> list[Person]:
        return list(self._people)

    def voiceprint(self, speech: np.ndarray) -> np.ndarray:
        with self._lock:
            if self._model is None:
                self._model = SpeakerModel(self._models_dir / "speaker")
        return self._model.voiceprint(speech)

    def who(self, speech: np.ndarray, first_look: bool = False) -> Person | None:
        """`speech` has the silence left out."""
        seconds = len(speech) / SAMPLE_RATE
        if seconds < 0.2 or not self._people:
            return None
        voice = self.voiceprint(speech)
        best = max(self._people, key=lambda p: float(p.voice @ voice))
        needed = FIRST_LOOK if first_look else SHORT if seconds < ENOUGH else LONG
        return best if float(best.voice @ voice) >= needed else None

    def learn(self, name: str, prints: list[np.ndarray], person_id: str | None = None) -> Person:
        """Remember a voice. The same name again replaces it. `person_id` is that of the profile, if there is one."""
        name = " ".join(name.split())[:40]
        if not name:
            raise LearningError("Enter a name first.")
        if any(float(a @ b) < SAME_PERSON for i, a in enumerate(prints) for b in prints[:i]):
            raise LearningError("Those sentences didn't sound like one person. Try again somewhere quieter.")
        voice = np.sum(prints, axis=0)
        voice /= np.linalg.norm(voice)
        for p in self._people:
            if p.name.casefold() != name.casefold() and float(p.voice @ voice) >= 0.6:
                raise LearningError(f"That sounds like {p.name}, whom I already know.")
        old = next((p for p in self._people if p.name.casefold() == name.casefold()), None)
        person = Person(person_id or (old.id if old else uuid.uuid4().hex), name, voice)
        self._save([p for p in self._people if p is not old] + [person])
        return person

    def forget(self, person_id: str) -> bool:
        left = [p for p in self._people if p.id != person_id]
        if len(left) == len(self._people):
            return False
        self._save(left)
        return True

    def rename(self, person_id: str, name: str) -> None:
        self._save([Person(p.id, name, p.voice) if p.id == person_id else p for p in self._people])

    def _save(self, people: list[Person]) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        partial = self._file.with_suffix(".part")
        # A voice identifies a person, so only this user may read it.
        with open(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
            rows = [{"id": p.id, "name": p.name, "voice": [round(float(x), 5) for x in p.voice]} for p in people]
            json.dump(rows, out, ensure_ascii=False)
        partial.replace(self._file)
        self._people = people
