"""Voice endpoints: /api/voice/speak (text to WAV) and /api/voice/listen (WebSocket).

The browser owns the microphone and speakers, so the server needs no audio
hardware or drivers.

Browser to server: binary frames of 16 kHz mono int16 audio, and JSON
{"type": "talk", "check": bool} | {"type": "finish" | "cancel"} | {"type": "wake", "enabled": bool}, {"type": "person", "id": str | null} for who is chosen on the page, and
{"type": "learn", "name": str} once for each sentence that is read to learn a voice.
Server to browser: JSON {"type": "ready" | "wake" | "listening" | "transcribing"
| "transcript" | "heard" | "stranger" | "idle" | "error" | "learnt_part" | "learnt" |
"not_learnt", "text": "...", "speaker": "...", "person": "..."}. `person` is
the id of a profile, empty for a voice it does not know, and null if Voice ID is off.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Request, Response, WebSocket, WebSocketDisconnect

from apps.api.schemas import SpeakRequest
from dhruv.config import Settings
from dhruv.preferences import GEMINI, file_for, save
from dhruv.profiles import Profile, ProfileChanges, Profiles, assistant_for, assistants_in_use
from dhruv.voice.download import DownloadError
from dhruv.voice.speaker import SAMPLES, LearningError, People

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/voice")
MAX_FRAME_BYTES = 64_000


class VoiceEngine:
    """Loads the speech models in the background so the server starts at once."""

    def __init__(self, settings: Settings, profiles: Profiles):
        self._settings = settings
        self._profiles = profiles
        self.status = "loading"
        self.error: str | None = None
        self.ears = None
        self._loading = threading.Lock()
        self.tts = None
        self.people = People(file_for(settings).parent, Path(settings.models_dir))

    def voices(self) -> People | None:
        """Those to tell apart, or None if Voice ID is off."""
        return self.people if self._settings.voice_id else None

    def speaks_hindi(self, person_id: str | None) -> bool:
        return assistant_for(self._settings, self._profiles.get(person_id)).language == "hi"

    def needs_other_ears(self) -> bool:
        """Whether somebody now uses an assistant that wasn't in use when the models were loaded."""
        return self.ears is not None and not set(assistants_in_use(self._settings, self._profiles)) <= set(
            self.ears.assistants
        )

    def learn(self, name: str, prints: list) -> str:
        """Remember a voice, and give its owner a profile."""
        known = self._profiles.named(name)
        person = self.people.learn(name, prints, known and known.id)
        if known is None:
            self._profiles.add(ProfileChanges(name=person.name), person.id)
        return person.name

    def start(self) -> None:
        """Load the models, or load them again after a change on the Settings screen."""
        self.status = "loading"
        self.error = None
        threading.Thread(target=self._load, daemon=True, name="voice-models").start()

    def _load(self) -> None:
        with self._loading:
            try:
                from dhruv.voice.listener import Listener
                from dhruv.voice.speech_to_text import Ears
                from dhruv.voice.text_to_speech import KokoroTTS

                ears = Ears(assistants_in_use(self._settings, self._profiles), self._settings.stt_model, self._settings.models_dir)
                tts = KokoroTTS(self._settings.tts_quality, self._settings.models_dir)
                Listener(lambda: ears)  # proves that it loads
                self.ears, self.tts, self.status = ears, tts, "ready"
                if self.needs_other_ears():  # somebody chose another language meanwhile
                    self.start()
            except Exception as e:
                logger.exception("Voice is unavailable")
                self.error = str(e)
                self.status = "unavailable"

    def synthesize(self, text: str, profile: Profile | None = None) -> tuple[bytes, str | None]:
        """WAV, and why Google's voice was replaced by an offline one, if it was."""
        from dhruv.voice import gemini_speech
        from dhruv.voice.text_to_speech import speakable, to_wav

        settings, problem = self._settings, None
        assistant = assistant_for(settings, profile)
        hindi = assistant.language == "hi"
        setting = f"{assistant.id}_voice"
        voice = (profile and getattr(profile, setting)) or getattr(settings, setting)
        if voice.startswith(GEMINI):
            if spoken := speakable(text):
                try:
                    audio = gemini_speech.synthesize(spoken, voice.removeprefix(GEMINI), settings.gemini_api_key)
                    return (audio if audio.startswith(b"RIFF") else to_wav(audio)), None
                except gemini_speech.GeminiSpeechError as e:
                    problem = f"{e} Using an offline voice."
            voice = "hm_omega" if hindi else "bm_george"
        return self.tts.synthesize(text, voice, settings.tts_speed), problem


@router.post("/speak")
async def speak(body: SpeakRequest, request: Request):
    engine: VoiceEngine = request.app.state.voice
    if engine.status != "ready":
        raise HTTPException(503, engine.error or "The voice is still loading")
    wav, problem = await asyncio.to_thread(engine.synthesize, body.text, request.app.state.profiles.get(body.person))
    return Response(wav, media_type="audio/wav", headers={"x-voice-problem": problem} if problem else None)


@router.get("/people")
def people(request: Request) -> list[dict]:
    return [{"id": p.id, "name": p.name} for p in request.app.state.voice.people.all()]


@router.delete("/people/{person_id}", status_code=204)
def forget(person_id: str, request: Request):
    state = request.app.state
    if not state.voice.people.forget(person_id):
        raise HTTPException(404, "I don't know that voice")
    without_voices(state)


def without_voices(state) -> None:
    """Voice ID can't stay on without any voice, or it would answer nobody."""
    if not state.voice.people.all() and state.settings.voice_id:
        save(state.settings, {"voice_id": False})


@router.websocket("/listen")
async def listen(socket: WebSocket):
    await socket.accept()
    engine: VoiceEngine = socket.app.state.voice
    if engine.status != "ready":
        await socket.send_json({"type": "error", "text": engine.error or "The voice is still loading"})
        return await socket.close()

    from dhruv.voice.listener import Listener

    async def run(step, *args) -> None:
        for event in await asyncio.to_thread(step, *args):
            person = event.person if engine.voices() else None
            await socket.send_json({"type": event.type, "text": event.text, "speaker": event.speaker, "person": person})
            if event.type == "transcribing":
                if learning is None:
                    await run(listener.transcribe)
                else:
                    await learn()

    learning: str | None = None  # the name of the person who is reading the sentences
    prints: list = []

    async def learn() -> None:
        nonlocal learning
        name, learning = learning, None
        speech = await asyncio.to_thread(listener.recording)
        try:
            if len(speech) < 16_000:
                raise LearningError("I heard too little. Read the whole sentence, close to the microphone.")
            prints.append(await asyncio.to_thread(engine.people.voiceprint, speech))
            if len(prints) < SAMPLES:
                return await socket.send_json({"type": "learnt_part", "text": str(len(prints))})
            learnt = await asyncio.to_thread(engine.learn, name, prints)
            await socket.send_json({"type": "learnt", "text": learnt})
        except (LearningError, DownloadError, httpx.HTTPError) as e:
            why = "I couldn't download the voice model." if isinstance(e, httpx.HTTPError) else str(e)
            await socket.send_json({"type": "not_learnt", "text": why})
        prints.clear()

    try:
        listener = await asyncio.to_thread(
            Listener, lambda: engine.ears, engine.voices, lambda: socket.app.state.settings.voice_guests, engine.speaks_hindi
        )
        await socket.send_json({"type": "ready", "text": ""})
        while True:
            message = await socket.receive()
            if message["type"] == "websocket.disconnect":
                return
            if (audio := message.get("bytes")) is not None:
                if len(audio) > MAX_FRAME_BYTES or len(audio) % 2:
                    return await socket.close(1003)
                await run(listener.feed, audio)
                continue
            command = json.loads(message["text"])
            if command["type"] == "learn":
                learning = str(command["name"])
                await run(listener.talk)
                continue
            if command["type"] == "person":
                listener.chosen = command["id"]
                continue
            if command["type"] in ("talk", "cancel"):
                learning = None
                prints.clear()
            if command["type"] == "talk":
                await run(listener.talk, bool(command.get("check")))
            elif command["type"] == "finish":
                await socket.send_json({"type": "transcribing", "text": ""})
                await (run(listener.transcribe) if learning is None else learn())
            elif command["type"] == "cancel":
                await run(listener.cancel)
            elif command["type"] == "wake":
                listener.wake_enabled = bool(command["enabled"])
    except WebSocketDisconnect:
        pass
    except (ValueError, KeyError, TypeError):
        await socket.close(1003)
