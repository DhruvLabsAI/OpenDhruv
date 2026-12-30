"""Turns a stream of microphone audio into wake events and transcripts.

One Listener per connected browser. There is no ready-made "Hey Dhruv" wake
word model, so while waiting it lets Whisper check the start of anything that
is said nearby. That happens on this machine. What isn't for the assistant is
only shown on the open page for a moment and never stored.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from dhruv.voice.speaker import ENOUGH, People
from dhruv.voice.speech_to_text import Ears
from dhruv.voice.vad import FRAME, SAMPLE_RATE, SpeechDetector


def _frames(seconds: float) -> int:
    return round(seconds * SAMPLE_RATE / FRAME)


PRE_ROLL = _frames(0.4)  # kept from before speech was detected, so "Hey" isn't cut off
WAKE_SILENCE = _frames(0.45)  # a pause this long after a phrase: check it
WAKE_CHECK = _frames(2.0)  # or check once this much was said
END_SILENCE = _frames(1.0)
NO_SPEECH = _frames(6)
LONGEST = _frames(20)


@dataclass(frozen=True)
class VoiceEvent:
    # "wake" | "heard" (something else, while waiting) | "listening" | "transcribing" | "transcript" | "idle"
    # | "stranger" (Voice ID doesn't know the voice)
    type: str
    text: str = ""
    speaker: str = ""  # a name, if Voice ID is on and knows the voice
    person: str = ""  # and the id of their profile


class Listener:
    def __init__(
        self,
        ears: Callable[[], Ears],
        people: Callable[[], People | None] = lambda: None,
        guests: Callable[[], bool] = lambda: False,
        speaks_hindi: Callable[[str | None], bool] = lambda person: True,
    ):
        """`ears` returns the current ones, as they change with the assistant.

        `people` returns the voices to tell apart, or None. `guests`: also listen to others.
        `speaks_hindi` says whether this person's assistant does.
        """
        self._ears = ears
        self._people = people
        self._guests = guests
        self._speaks_hindi = speaks_hindi
        self.chosen: str | None = None  # who is chosen on the page, for when Voice ID is off
        self._detector = SpeechDetector()
        self._pending = np.zeros(0, dtype=np.int16)
        self.wake_enabled = False
        self._wait()

    def _wait(self) -> None:
        """Back to waiting for the wake phrase."""
        self._start(recording=False)

    def _start(self, recording: bool, check: bool = True) -> None:
        self._check = check  # the voice, if Voice ID is on
        self._wake_speech = np.zeros(0, dtype=np.float32)  # "Hey Jarvis", when the question came after a pause
        self._voiced: list[bool] = []  # which frames of the audio are speech
        self._recording = recording
        self._audio: list[np.ndarray] = []
        self._heard = False  # speech since the start
        self._quiet = 0  # frames since the last speech
        self._ignoring = False  # this phrase isn't for us; wait until it ends
        self._addressed = False  # the audio starts with "Hey Dhruv"

    def talk(self, check: bool = False) -> list[VoiceEvent]:
        """Start recording now, without the wake phrase.

        Whoever presses the button may talk. `check` is for listening that starts by itself.
        """
        self._pending = np.zeros(0, dtype=np.int16)
        self._detector.reset()
        self._start(recording=True, check=check)
        return [VoiceEvent("listening")]

    def cancel(self) -> list[VoiceEvent]:
        self._wait()
        return [VoiceEvent("idle")]

    def feed(self, pcm: bytes) -> list[VoiceEvent]:
        """Take 16 kHz mono int16 audio. After "transcribing", call `transcribe`."""
        self._pending = np.concatenate([self._pending, np.frombuffer(pcm, dtype=np.int16)])
        events: list[VoiceEvent] = []
        while len(self._pending) >= FRAME:
            frame, self._pending = self._pending[:FRAME], self._pending[FRAME:]
            if not self._recording and not self.wake_enabled:
                continue
            speech = self._detector.is_speech(frame)
            self._heard = self._heard or speech
            self._quiet = 0 if speech else self._quiet + 1
            self._audio.append(frame)
            self._voiced.append(speech)
            if self._recording:
                length = len(self._audio)
                if (
                    (self._heard and self._quiet >= END_SILENCE)
                    or (not self._heard and length >= NO_SPEECH)
                    or length >= LONGEST
                ):
                    events.append(VoiceEvent("transcribing"))
                    return events
            elif event := self._check_for_wake():
                events.append(event)
        return events

    def _check_for_wake(self) -> VoiceEvent | None:
        if not self._heard:
            del self._audio[:-PRE_ROLL], self._voiced[:-PRE_ROLL]
            return None
        paused = self._quiet >= WAKE_SILENCE
        if self._ignoring:
            self._audio.clear()
            self._voiced.clear()
            if paused:
                self._wait()
            return None
        if not paused and len(self._audio) < PRE_ROLL + WAKE_CHECK:
            return None

        text, match = self._ears().wake_phrase(self._samples())
        if not match:
            if paused:
                self._wait()
            else:
                self._ignoring = True
            return VoiceEvent("heard", text) if text else None
        person, speech = None, self._speech()
        if people := self._people():
            person = people.who(speech, first_look=True)
            if person is None and not self._guests():
                if paused:
                    self._wait()
                else:
                    self._ignoring = True
                return VoiceEvent("stranger")
        if match.end() == len(match.string):  # only "Hey Dhruv": the question comes next
            self._start(recording=True)
            self._wake_speech = speech
        else:  # "Hey Dhruv, what's...": keep recording until the sentence ends
            self._recording = self._addressed = True
        return VoiceEvent("wake", speaker=person.name if person else "", person=person.id if person else "")

    def transcribe(self) -> list[VoiceEvent]:
        """Finish the current recording."""
        text, person, chosen = "", None, self.chosen
        if self._recording and self._heard:
            if people := self._people():
                chosen = None  # the voice decides
                speech = self._speech()
                if len(speech) < ENOUGH * SAMPLE_RATE:  # too little to go by, so add the "Hey Jarvis"
                    speech = np.concatenate([self._wake_speech, speech])
                person = people.who(speech)
                if person is None and self._check and not self._guests():
                    self._wait()
                    return [VoiceEvent("stranger"), VoiceEvent("idle")]
            hindi = self._speaks_hindi(person.id if person else chosen)
            text = self._ears().question(self._samples(), self._addressed, hindi)
        self._wait()
        if not text:
            return [VoiceEvent("idle")]
        return [VoiceEvent("transcript", text, person.name if person else "", person.id if person else "")]

    def recording(self) -> np.ndarray:
        """Finish the current recording and hand over its speech, for learning a voice."""
        speech = self._speech() if self._recording else np.zeros(0, dtype=np.float32)
        self._wait()
        return speech

    def _speech(self) -> np.ndarray:
        """The audio without its silences."""
        frames = [frame for frame, voiced in zip(self._audio, self._voiced, strict=True) if voiced]
        return np.concatenate(frames or [np.zeros(0, np.int16)]).astype(np.float32) / 32768.0

    def _samples(self) -> np.ndarray:
        return np.concatenate(self._audio).astype(np.float32) / 32768.0
