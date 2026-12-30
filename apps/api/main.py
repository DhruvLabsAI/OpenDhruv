"""Dhruv server: the web app at / and its API under /api.

Run with: uvicorn apps.api.main:app --host 127.0.0.1 --port 8766
"""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psutil
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from apps.api import people, voice
from apps.api import settings as settings_api
from apps.api.schemas import (
    ActivityOut,
    ChatRequest,
    ChatResponse,
    ConversationDetailOut,
    ConversationOut,
    EventOut,
    LoginRequest,
    ReminderIn,
    ReminderOut,
    SourceRef,
    StatusOut,
)
from apps.api.security import AccessMiddleware, set_session, token_matches
from dhruv import instant, plugins
from dhruv.activity import ActivityLog
from dhruv.agent.orchestrator import Orchestrator
from dhruv.agent.router import build_plain_provider, build_provider
from dhruv.assistants import ASSISTANTS
from dhruv.briefing import BriefingError, create_briefing, is_briefing_request, upcoming_events
from dhruv.config import Settings, get_settings
from dhruv.google_account import GoogleSignIn
from dhruv.memory.repository import MemoryRepository
from dhruv.models.provider import ModelProviderError
from dhruv.preferences import load_into
from dhruv.profiles import (
    SHARED,
    ProfileChanges,
    Profiles,
    about,
    asking,
    assistant_for,
    is_private,
    visible_to,
)
from dhruv.reminders import ReminderError, ReminderStore, reminder_tools
from dhruv.storage.database import Database
from dhruv.tracker import TrackerError, due_items, tracker_tools
from dhruv.weather import current_weather

WEB = Path(__file__).resolve().parents[1] / "web"
TRACKER_PAUSE = 30  # seconds between looks at the tracker
TRACKER_SPAN = timedelta(hours=24)  # how far back and ahead to take what is due
PLUGIN_PAUSE = 20  # seconds between looks for plugin jobs that are due
log = logging.getLogger(__name__)


class WebFiles(StaticFiles):
    """Browsers check for a newer version each time, so updates show up at once."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["cache-control"] = "no-cache"
        return response


def repository(request: Request) -> MemoryRepository:
    return request.app.state.repository


def reminders(request: Request) -> ReminderStore:
    return request.app.state.reminders


def mirror_tracker(state, now: datetime) -> None:
    """Reminders for what falls due in the tracker, so that it is announced like any other."""
    profiles = state.profiles
    everyone = {profiles.viewer(p.id).casefold(): p.id for p in profiles.all()}
    wanted = {}
    for source, words, owner, due in due_items(state.settings.tracker_url, now - TRACKER_SPAN, now + TRACKER_SPAN):
        person = everyone.get(owner.casefold()) if owner else None
        if owner and everyone and not person:
            continue  # someone without a profile: nobody here should hear it
        wanted[source] = (words, due, person)
    state.reminders.mirror(wanted)


async def watch_tracker(state) -> None:
    while True:
        await asyncio.sleep(TRACKER_PAUSE)
        if not state.settings.tracker_url:
            continue
        try:
            await asyncio.to_thread(mirror_tracker, state, datetime.now())
        except TrackerError:
            pass  # not running: keep what we have
        except Exception:
            log.exception("Could not look for due entries in the tracker")


async def run_plugin_jobs(state) -> None:
    """Background jobs of plugins. What a job returns is said aloud to everyone, like a reminder."""
    while True:
        await asyncio.sleep(PLUGIN_PAUSE)
        for plugin, job in state.plugins.due_jobs():
            try:
                said = await asyncio.to_thread(job)
            except Exception as e:  # noqa: BLE001 - a plugin's mistake must not reach Dhruv
                log.warning("Plugin %s job failed: %s", plugin.name, e)
                plugin.error = f"{type(e).__name__}: {e}"
                continue
            if said:
                state.reminders.add(str(said)[:300], datetime.now())


def create_app(settings: Settings | None = None, provider=None, load_voice: bool = True) -> FastAPI:
    """`provider` and `load_voice` let tests run without a model or audio."""
    settings = settings or get_settings()
    load_into(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(settings.database_url or settings.db_path)
        state = app.state
        state.settings, state.google = settings, GoogleSignIn()
        state.repository, state.reminders = MemoryRepository(db), ReminderStore(db)
        state.activity = ActivityLog(db)
        state.profiles = Profiles(Path(settings.db_path).parent)
        state.plugins = await asyncio.to_thread(plugins.Plugins, plugins.PLUGINS_DIR, settings.plugins)
        state.activity.add("started")
        state.provider, state.provider_error = provider, None
        if provider is None:
            try:
                state.provider = await asyncio.to_thread(
                    build_provider, settings, 
                    reminder_tools(state.reminders) + tracker_tools(settings.tracker_url, state.profiles.viewer)
                    + state.plugins.tools(),
                )
            except ModelProviderError as e:
                state.provider_error = str(e)  # history and reminders still work
        state.voice = voice.VoiceEngine(settings, state.profiles)
        for known in state.voice.people.all():  # voices learnt before there were profiles
            if not state.profiles.get(known.id) and not state.profiles.named(known.name):
                state.profiles.add(ProfileChanges(name=known.name), known.id)
        if load_voice:
            state.voice.start()
        watching = asyncio.create_task(watch_tracker(state))
        jobs = asyncio.create_task(run_plugin_jobs(state))
        yield
        watching.cancel()
        jobs.cancel()

    app = FastAPI(title="Dhruv", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(AccessMiddleware, settings=settings)
    app.include_router(voice.router)
    app.include_router(people.router)
    app.include_router(settings_api.router)
    app.mount("/static", WebFiles(directory=WEB), name="static")

    # ---- pages ----------------------------------------------------------

    @app.get("/")
    async def home():
        return FileResponse(WEB / "index.html", headers={"cache-control": "no-cache"})

    @app.get("/login")
    async def login_page():
        return FileResponse(WEB / "login.html")

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok", "name": ASSISTANTS[settings.assistant].name}

    @app.post("/api/login", status_code=204)
    async def login(body: LoginRequest, request: Request, response: Response):
        token = settings.dhruv_access_token
        if not token or not token_matches(body.token, token):
            await asyncio.sleep(1)  # slows down guessing
            raise HTTPException(401, "That access token is not right")
        set_session(response, request, token)

    # ---- chat -----------------------------------------------------------

    @app.post("/api/chat", response_model=ChatResponse)
    async def chat(body: ChatRequest, request: Request, repo: MemoryRepository = Depends(repository)):
        state = request.app.state
        person = state.profiles.get(body.person)
        assistant = assistant_for(settings, person)
        asking.set(person.id if person else None)
        who = about(person, state.profiles.all())
        if settings.instant_commands:
            started = time.monotonic()
            done = await asyncio.to_thread(instant.answer, body.text, state.reminders, assistant.language == "hi")
            if done:
                seconds = round(time.monotonic() - started, 1)
                state.activity.add(
                    "question", assistant=assistant.name, spoken=body.spoken, seconds=seconds, detail="instant"
                )
                return ChatResponse(
                    conversation_id=body.conversation_id, reply=done.reply, mood=done.mood, provider="instant", model="",
                    tools_used=["timer"] if done.timers_changed else [], volume=done.volume,
                )  # fmt: skip
        if state.plugins.loaded():
            started = time.monotonic()
            hindi = assistant.language == "hi"
            reply = await asyncio.to_thread(state.plugins.answer, body.text, person.id if person else None, hindi)
            if reply:
                seconds = round(time.monotonic() - started, 1)
                state.activity.add(
                    "question", assistant=assistant.name, spoken=body.spoken, seconds=seconds, detail="plugin"
                )
                return ChatResponse(
                    conversation_id=body.conversation_id, reply=reply, mood="neutral", provider="plugin", model="",
                    tools_used=[],
                )  # fmt: skip
        if state.provider is None:
            raise HTTPException(503, state.provider_error or "No model provider is configured")
        briefing = is_briefing_request(body.text)
        started = time.monotonic()

        def log(**values):
            kind = "briefing" if briefing else "question"
            seconds = round(time.monotonic() - started, 1)
            state.activity.add(kind, assistant=assistant.name, spoken=body.spoken, seconds=seconds, **values)

        try:
            if briefing:
                text = await create_briefing(
                    build_plain_provider(settings), assistant, settings.tracker_url,
                    google=person.google if person else not state.profiles.all(), about=who,
                    viewer=state.profiles.viewer(person and person.id),
                    wishes=f"What {person.name} wants from the briefing: {person.briefing}" if person and person.briefing else "",
                )  # fmt: skip
                log()
                return ChatResponse(
                    conversation_id=body.conversation_id, reply=text, provider="briefing", model="",
                )  # fmt: skip
            result = await Orchestrator(repo, state.provider, assistant).chat(
                body.text,
                conversation_id=body.conversation_id,
                project=person.project if person else SHARED if is_private(body.project) else body.project,
                visible=[*visible_to(person), body.project] if not is_private(body.project) else visible_to(person),
                about=who,
            )
        except BriefingError as e:
            log(ok=False, detail=str(e))
            raise HTTPException(503, str(e)) from e
        except ModelProviderError as e:
            log(ok=False, detail=str(e))
            raise HTTPException(502, str(e)) from e
        log(detail=",".join(dict.fromkeys(result.tools_used)) or None, subject_id=result.message_id)
        return ChatResponse(
            conversation_id=result.conversation_id,
            reply=result.reply,
            mood=result.mood,
            provider=result.provider,
            model=result.model,
            sources=[SourceRef.model_validate(s) for s in result.sources],
            tools_used=result.tools_used,
        )

    def projects(request: Request, person: str | None = None, project: str | None = None) -> list[str]:
        """Those whose chats may be shown."""
        if project and not is_private(project) and project != SHARED:
            return [project]
        return visible_to(request.app.state.profiles.get(person))

    def not_hidden(conversation_id: str, repo: MemoryRepository, visible: list[str]):
        conversation = repo.get_conversation(conversation_id)
        if conversation is None or (is_private(conversation.project) and conversation.project not in visible):
            raise HTTPException(404, "That chat no longer exists")
        return conversation

    @app.get("/api/conversations", response_model=list[ConversationOut])
    def list_conversations(
        limit: int = Query(100, le=500),
        visible: list[str] = Depends(projects),
        repo: MemoryRepository = Depends(repository),
    ):
        return repo.list_conversations(project=visible, limit=limit)

    @app.get("/api/conversations/{conversation_id}", response_model=ConversationDetailOut)
    def get_conversation(
        conversation_id: str, visible: list[str] = Depends(projects), repo: MemoryRepository = Depends(repository)
    ):
        return not_hidden(conversation_id, repo, visible)

    @app.post("/api/conversations/{conversation_id}/share", status_code=204)
    def share_conversation(
        conversation_id: str, visible: list[str] = Depends(projects), repo: MemoryRepository = Depends(repository)
    ):
        not_hidden(conversation_id, repo, visible)
        repo.share_conversation(conversation_id, SHARED)

    @app.delete("/api/conversations/{conversation_id}", status_code=204)
    def delete_conversation(
        conversation_id: str, visible: list[str] = Depends(projects), repo: MemoryRepository = Depends(repository)
    ):
        not_hidden(conversation_id, repo, visible)
        repo.delete_conversation(conversation_id)

    @app.get("/api/search", response_model=list[SourceRef])
    def search(
        q: str,
        limit: int = Query(20, le=50),
        visible: list[str] = Depends(projects),
        repo: MemoryRepository = Depends(repository),
    ):
        return repo.search_messages(q, project=visible, limit=limit)

    # ---- dashboard ------------------------------------------------------

    @app.get("/api/events", response_model=list[EventOut])
    async def events(request: Request, person: str | None = None):
        profiles = request.app.state.profiles
        if everyone := profiles.all():  # the calendar is one person's
            profile = profiles.get(person)
            if profile is None or not profile.google:
                name = profile.name if profile else " or ".join(p.name for p in everyone)
                raise HTTPException(503, f"The calendar is only shown to people who have it in their profile. {name} can turn it on in Settings.")
        try:
            return await upcoming_events()
        except BriefingError as e:
            raise HTTPException(503, str(e)) from e

    @app.get("/api/weather")
    async def weather():
        if not settings.weather_city:
            return None
        return await current_weather(settings.weather_city, settings.weather_unit)

    @app.get("/api/reminders", response_model=list[ReminderOut])
    def list_reminders(request: Request, person: str | None = None, store: ReminderStore = Depends(reminders)):
        profiles = request.app.state.profiles
        me, shown, now = profiles.get(person), [], datetime.now(UTC)
        for r in store.list():
            values = {"id": r.id, "text": r.text, "due_at": r.due_at, "announced": r.announced}
            if r.owner is None or (me and r.owner == me.id):
                shown.append(ReminderOut(**values, personal=r.owner is not None))
            elif not r.announced and r.due_at <= now and (owner := profiles.get(r.owner)):
                shown.append(ReminderOut(**values | {"text": ""}, personal=True, waiting_for=owner.name))
        return shown

    @app.post("/api/reminders", response_model=ReminderOut, status_code=201)
    def add_reminder(body: ReminderIn, request: Request, store: ReminderStore = Depends(reminders)):
        owner = request.app.state.profiles.get(body.person)
        try:
            added = store.add(body.text, body.due_at, owner and owner.id)
            return ReminderOut(
                id=added.id, text=added.text, due_at=added.due_at, announced=False, personal=owner is not None
            )
        except ReminderError as e:
            raise HTTPException(422, str(e)) from e

    @app.post("/api/reminders/{reminder_id}/claim")
    def claim_reminder(reminder_id: str, request: Request, store: ReminderStore = Depends(reminders)) -> bool:
        claimed = store.claim(reminder_id)
        if claimed:
            request.app.state.activity.add("reminder", subject_id=reminder_id)
        return claimed

    @app.post("/api/reminders/{reminder_id}/share", status_code=204)
    def share_reminder(reminder_id: str, store: ReminderStore = Depends(reminders)):
        if not store.share(reminder_id):
            raise HTTPException(404, "That reminder no longer exists")

    @app.delete("/api/reminders/{reminder_id}", status_code=204)
    def delete_reminder(reminder_id: str, store: ReminderStore = Depends(reminders)):
        if not store.delete(reminder_id):
            raise HTTPException(404, "That reminder no longer exists")

    @app.get("/api/activity", response_model=ActivityOut)
    def activity(request: Request, limit: int = Query(200, ge=1, le=1000), person: str | None = None):
        log, me = request.app.state.activity, request.app.state.profiles.get(person)
        everyone = [p.project for p in request.app.state.profiles.all()]
        hidden = set(everyone) - set(visible_to(me))
        return {"totals": log.totals(), "entries": log.entries(limit, hidden, me and me.id)}

    @app.delete("/api/activity", status_code=204)
    def clear_activity(request: Request):
        request.app.state.activity.clear()

    @app.get("/api/status", response_model=StatusOut)
    def status(request: Request):
        state = request.app.state
        memory, disk = psutil.virtual_memory(), psutil.disk_usage(str(Path(settings.db_path).parent))
        battery = psutil.sensors_battery()
        return StatusOut(
            provider=state.provider.name if state.provider else None,
            provider_error=state.provider_error,
            model=getattr(state.provider, "_model", None),
            voice=state.voice.status,
            voice_error=state.voice.error,
            cpu_percent=psutil.cpu_percent(),
            memory_used=memory.total - memory.available,
            memory_total=memory.total,
            disk_used=disk.used,
            disk_total=disk.total,
            temperature=_cpu_temperature(),
            battery_percent=battery.percent if battery else None,
            uptime_seconds=int(time.time() - psutil.boot_time()),
        )

    return app


def _cpu_temperature() -> float | None:
    """Available on Linux; macOS does not expose it."""
    sensors = getattr(psutil, "sensors_temperatures", dict)()
    for name in ("coretemp", "k10temp", "acpitz"):
        if sensors.get(name):
            return max(s.current for s in sensors[name])
    return None


def __getattr__(name: str):
    # `apps.api.main:app` for uvicorn, built on demand so tests can import this module freely.
    if name == "app":
        return create_app()
    raise AttributeError(name)
