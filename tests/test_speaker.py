"""Voice ID, with voices that are only pretended: a voice is a direction, and the first sample says whose it is."""

import json
import os
import re

import numpy as np
import pytest

from dhruv.voice import speaker
from dhruv.voice.listener import Listener
from dhruv.voice.speaker import LearningError, People

VOICES = {0.1: [1, 0, 0], 0.2: [0, 1, 0], 0.3: [0.38, 0, 0.925], 0.4: [0.8, 0.6, 0]}


def speech(who, seconds=2.0):
    return np.full(round(seconds * 16_000), who, np.float32)


@pytest.fixture
def people(tmp_path, monkeypatch):
    monkeypatch.setattr(People, "voiceprint", lambda _, audio: np.array(VOICES[round(float(audio.max()), 1)], np.float32))
    return People(tmp_path, tmp_path)


def test_learning_and_recognising(people, tmp_path):
    ann = people.learn(" Ann  Lee ", [people.voiceprint(speech(0.1))] * 3)
    assert ann.name == "Ann Lee" and people.who(speech(0.1)) == ann and people.who(speech(0.2)) is None
    # Not quite Ann: enough at first and for a short phrase, too little for a whole sentence.
    assert people.who(speech(0.3), first_look=True) == ann == people.who(speech(0.3, 1.0))
    assert people.who(speech(0.3)) is None and people.who(speech(0.1, 0.1)) is None
    [kept] = People(tmp_path, tmp_path).all()  # after a restart
    assert kept.id == ann.id and np.allclose(kept.voice, ann.voice)
    if os.name == "posix":
        assert (tmp_path / "voices.json").stat().st_mode & 0o777 == 0o600
    assert set(json.loads((tmp_path / "voices.json").read_text())[0]) == {"id", "name", "voice"}
    assert people.forget(ann.id) and not people.forget(ann.id) and people.who(speech(0.1)) is None


def test_what_it_refuses_to_learn(people):
    one, other, alike = (people.voiceprint(speech(v)) for v in (0.1, 0.2, 0.4))
    with pytest.raises(LearningError, match="one person"):
        people.learn("Ann", [one, one, other])
    with pytest.raises(LearningError, match="name"):
        people.learn("  ", [one] * 3)
    ann = people.learn("Ann", [one] * 3)
    with pytest.raises(LearningError, match="sounds like Ann"):
        people.learn("Bob", [alike] * 3)
    assert people.learn("ann", [alike] * 3).id == ann.id and len(people.all()) == 1  # learnt again


class Ears:
    def wake_phrase(self, audio):
        text = "Hey Jarvis" if len(audio) < 16_000 * 1.9 else "Hey Jarvis, what now"
        return text, re.match("Hey Jarvis", text)

    def question(self, audio, addressed=False, hindi=True):
        return "what now"


@pytest.fixture
def listener(people, monkeypatch):
    monkeypatch.setattr("dhruv.voice.listener.SpeechDetector", lambda: type("D", (), {
        "reset": lambda s: None, "is_speech": lambda s, frame: bool(frame.any())})())  # fmt: skip
    people.learn("Ann", [people.voiceprint(speech(0.1))] * 3)
    listener = Listener(Ears, lambda: people)
    listener.wake_enabled = True
    return listener


def play(listener, *parts):
    events = []
    for who, seconds in parts:
        pcm = (speech(who, seconds) * 32768).round().astype(np.int16)
        for i in range(0, len(pcm), 1280):
            events += listener.feed(pcm[i : i + 1280].tobytes())
            if events and events[-1].type == "transcribing":
                events += listener.transcribe()
    return [(e.type, e.speaker) for e in events]


HEARD = [("wake", "Ann"), ("transcribing", ""), ("transcript", "Ann")]


def test_known_voices_are_answered(listener):
    assert play(listener, (0, 1), (0.1, 3), (0, 2)) == HEARD  # in one breath
    assert play(listener, (0.1, 1), (0, 0.7), (0.1, 2), (0, 2)) == HEARD  # with a pause
    assert play(listener, (0.1, 1), (0, 0.7), (0.1, 0.3), (0, 2)) == HEARD  # and a very short question


def test_strangers_are_not(listener):
    assert play(listener, (0.2, 3), (0, 2)) == [("stranger", "")]
    assert play(listener, (0.1, 1), (0, 0.7), (0.2, 2), (0, 2))[1:] == [("transcribing", ""), ("stranger", ""), ("idle", "")]
    assert play(listener, (0.1, 3), (0, 2)) == HEARD  # and then it still works


def test_the_button_is_for_everyone_but_listening_by_itself_is_not(listener):
    listener.talk()
    assert play(listener, (0.2, 2), (0, 2)) == [("transcribing", ""), ("transcript", "")]
    listener.talk(check=True)
    assert play(listener, (0.2, 2), (0, 2)) == [("transcribing", ""), ("stranger", ""), ("idle", "")]


def test_without_voice_id_everyone_is_answered(listener):
    listener._people = lambda: None
    assert [t for t, _ in play(listener, (0.2, 3), (0, 2))] == ["wake", "transcribing", "transcript"]


def test_features_have_the_shape_the_model_wants():
    got = speaker.features(np.random.default_rng(1).normal(0, 0.1, 16_000).astype(np.float32))
    assert got.shape == (98, 80) and got.dtype == np.float32 and np.allclose(got.mean(axis=0), 0, atol=1e-4)
