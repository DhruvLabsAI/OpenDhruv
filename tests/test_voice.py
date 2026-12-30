"""Runs the real speech models: Kokoro says a phrase and the listener must understand it."""

import io
import wave

import numpy as np
import pytest

from dhruv.assistants import ASSISTANTS
from dhruv.config import Settings
from dhruv.voice.listener import Listener
from dhruv.voice.speech_to_text import Ears
from dhruv.voice.text_to_speech import KokoroTTS

BLOCK = 2560  # what the browser sends: 80 ms of int16


@pytest.fixture(scope="module")
def models():
    settings = Settings(_env_file=None)
    return (
        KokoroTTS(settings.tts_quality, settings.models_dir),
        {id: Ears([a], settings.stt_model, settings.models_dir) for id, a in ASSISTANTS.items()},
    )


def spoken(tts, text, voice="bm_george"):
    with wave.open(io.BytesIO(tts.synthesize(text, voice))) as wav:
        samples = np.frombuffer(wav.readframes(wav.getnframes()), np.int16)
        at = np.arange(0, len(samples), wav.getframerate() / 16_000)
    return np.interp(at, np.arange(len(samples)), samples).astype(np.int16)


def silence(seconds):
    return np.zeros(int(seconds * 16_000), np.int16)


def play(listener, *parts):
    audio, events = np.concatenate(parts).tobytes(), []
    for start in range(0, len(audio), BLOCK):
        events += [e for e in listener.feed(audio[start : start + BLOCK]) if e.type != "heard"]
        if events and events[-1].type == "transcribing":
            events += listener.transcribe()
    return events


@pytest.fixture
def waiting(models):
    return waiting_for(models, "dhruv")


def waiting_for(models, assistant):
    listener = Listener(lambda: models[1][assistant])
    listener.wake_enabled = True
    return listener


def test_wake_phrase_then_question(models, waiting):
    tts, _ = models
    events = play(
        waiting, silence(1), spoken(tts, "Hey Dhruv!"), silence(0.8),
        spoken(tts, "What is the capital of France?"), silence(2),
    )  # fmt: skip
    assert [e.type for e in events] == ["wake", "transcribing", "transcript"]
    assert events[-1].text.lower().startswith("what is the capital of france")


def test_wake_phrase_and_question_in_one_breath(models, waiting):
    events = play(waiting, spoken(models[0], "Hey Dhruv, what is the capital of France?"), silence(2))
    assert [e.type for e in events] == ["wake", "transcribing", "transcript"]
    assert events[-1].text.lower().startswith("what is the capital of france")


def test_other_speech_and_noise_are_ignored(models, waiting):
    noise = (np.random.default_rng(1).normal(0, 1500, 16_000 * 4)).astype(np.int16)
    others = ["What is the capital of France?", "They drove home after the long meeting, and it was raining.", "Hey there, how was the drive?"]
    parts = [part for text in others for part in (spoken(models[0], text), silence(1))]
    assert play(waiting, *parts, noise, silence(1)) == []


def test_the_page_is_told_what_was_heard_instead(models, waiting):
    audio = np.concatenate([spoken(models[0], "What is the capital of France?"), silence(1)]).tobytes()
    events = [e for i in range(0, len(audio), BLOCK) for e in waiting.feed(audio[i : i + BLOCK])]
    assert [e.type for e in events] == ["heard"] and "capital" in events[0].text


@pytest.mark.parametrize("text, wakes", [
    ("Jarvis, what time is it?", True), ("Hey, Java.", True), ("Hey, job is", True), ("Hage harvest", True),
    ("Good job.", False), ("Java is a language.", False), ("Hey there", False), ("Harvest time", False)])
def test_mishearings_of_jarvis(text, wakes):
    assert bool(ASSISTANTS["jarvis"].wake.match(text)) is wakes


def test_talk_button_and_silence(models):
    listener = Listener(lambda: models[1]["jarvis"])
    listener.talk()
    assert [e.type for e in play(listener, silence(7))] == ["transcribing", "idle"]


def test_text_with_nothing_to_say_is_still_valid_audio(models):
    assert models[0].synthesize("---")[:4] == b"RIFF"


def test_each_assistant_only_answers_to_its_own_name(models):
    question = "Hey {}, what is the capital of France?"
    for called in ("Dhruv", "Jarvis"):
        audio = spoken(models[0], question.format(called))
        for assistant in ("dhruv", "jarvis"):
            events = play(waiting_for(models, assistant), audio, silence(2))
            if assistant == called.lower():
                assert events[-1].text.lower().startswith("what is the capital of france")
            else:
                assert events == []


def test_hindi_question(models, waiting):
    events = play(waiting, spoken(models[0], "हे ध्रुव, भारत की राजधानी क्या है?", "hm_omega"), silence(2))
    assert [e.type for e in events] == ["wake", "transcribing", "transcript"]
    # The small model misspells some words, but the language model can read this.
    assert events[-1].text.rstrip("?।").endswith("क्या है") and "ध्र" not in events[-1].text


def test_language_marks_are_not_read_aloud(models):
    said = []
    kokoro = models[0]._kokoro
    create, kokoro.create = kokoro.create, lambda sounds, **k: said.append(sounds) or create(sounds, **k)
    try:
        models[0].synthesize("मुझे laptop चाहिए।", "hm_omega")
    finally:
        kokoro.create = create
    assert "(" not in said[0]


def test_both_assistants_can_listen_side_by_side(models):
    tts, _ = models
    settings = Settings(_env_file=None)
    both = Ears(list(ASSISTANTS.values()), settings.stt_model, settings.models_dir)
    listener = Listener(lambda: both, speaks_hindi=lambda person: person == "neha")
    listener.wake_enabled = True
    for name, voice in (("Jarvis", "bm_george"), ("Dhruv", "hm_omega")):
        events = play(listener, spoken(tts, f"Hey {name}, what is the capital of France?", voice), silence(2))
        assert events[-1].text.lower().startswith("what is the capital of france")
    listener.chosen = "neha"
    events = play(listener, spoken(tts, "हे ध्रुव, भारत की राजधानी क्या है?", "hm_omega"), silence(2))
    assert events[-1].text.rstrip("?।").endswith("क्या है")
