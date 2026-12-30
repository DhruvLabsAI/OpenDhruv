"""The Settings screen: read, change and apply settings without a restart."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import RedirectResponse

from apps.api.security import is_local, opened_at_localhost, set_session
from dhruv import preferences
from dhruv.agent.router import build_provider
from dhruv.assistants import ASSISTANTS
from dhruv.google_account import GoogleSignInError
from dhruv.models.provider import ModelProviderError
from dhruv.plugins import Plugins
from dhruv.preferences import GEMINI, MODEL_FIELDS, SECRETS, SPEECH_MODEL_FIELDS, VOICES, Preferences
from dhruv.reminders import reminder_tools
from dhruv.tracker import Tracker, TrackerError, tracker_tools
from dhruv.voice import gemini_speech

router = APIRouter(prefix="/api")
_changing = asyncio.Lock()


def _view(request: Request) -> dict:
    state = request.app.state
    settings = state.settings
    names = Preferences.model_fields.keys()
    return {
        "values": {n: getattr(settings, n) for n in names if n not in SECRETS},
        # Keys never leave the server, only their last characters.
        "secrets": {n: f"\u2026{v[-4:]}" if (v := getattr(settings, n)) else None for n in SECRETS},
        "voices": VOICES,
        "assistants": [{"id": a.id, "name": a.name, "language": a.language} for a in ASSISTANTS.values()],
        "google": {
            "connected": state.google.connected(),
            "error": state.google.error,
            "can_connect": opened_at_localhost(request.scope),
        },
        "file": str(preferences.file_for(settings)),
        "plugins": state.plugins.describe(settings.plugins),
    }


@router.get("/settings")
def read_settings(request: Request):
    return _view(request)


@router.put("/settings")
async def change_settings(body: Preferences, request: Request, response: Response):
    changes = body.model_dump(exclude_unset=True)
    state = request.app.state
    settings = state.settings
    async with _changing:
        wanted = settings.model_copy(update=changes)
        if not wanted.dhruv_access_token:
            if wanted.allow_devices:
                raise HTTPException(422, "Other devices need an access token. Set one first.")
            if "dhruv_access_token" in changes and not is_local(request.scope):
                raise HTTPException(422, "Only the computer this runs on can remove the token.")
        if changes.get("voice_id") and not state.voice.people.all():
            raise HTTPException(422, "Teach me at least one voice first.")
        if not wanted.gemini_api_key and any(v.startswith(GEMINI) for v in (wanted.dhruv_voice, wanted.jarvis_voice)):
            raise HTTPException(422, "Google's voices need a Gemini API key. Add it in Settings, under Voice.")
        if changes.get("gemini_api_key"):
            try:
                await asyncio.to_thread(gemini_speech.check_key, changes["gemini_api_key"])
            except gemini_speech.GeminiSpeechError as e:
                raise HTTPException(422, str(e)) from e
        if MODEL_FIELDS & changes.keys():
            if changes.get("anthropic_api_key"):
                await _check_anthropic_key(changes["anthropic_api_key"])
            try:
                plugins = state.plugins
                if "plugins" in changes:
                    plugins = await asyncio.to_thread(Plugins, plugins.folder, wanted.plugins)
                tools = reminder_tools(state.reminders) + tracker_tools(wanted.tracker_url, state.profiles.viewer)
                provider = await asyncio.to_thread(build_provider, wanted, tools + plugins.tools())
            except ModelProviderError as e:
                if changes.keys() - {"plugins"}:
                    raise HTTPException(422, str(e)) from e
                provider = state.provider  # no model yet: plugin commands still work without one
            if provider is not state.provider:
                state.provider, state.provider_error = provider, None
            state.plugins = plugins
        await asyncio.to_thread(preferences.save, settings, changes)
        state.activity.add("settings", detail=",".join(changes))  # names only, never values
        if SPEECH_MODEL_FIELDS & changes.keys() or state.voice.needs_other_ears():
            state.voice.start()
        if changes.get("dhruv_access_token"):
            set_session(response, request, settings.dhruv_access_token)  # stay signed in
    return _view(request)


async def _check_anthropic_key(key: str) -> None:
    import anthropic

    try:
        async with anthropic.AsyncAnthropic(api_key=key, timeout=15, max_retries=1) as client:
            await client.models.list(limit=1)
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
        raise HTTPException(422, "Anthropic does not accept that key.") from e
    except anthropic.AnthropicError as e:
        raise HTTPException(502, "Could not reach Anthropic to check the key.") from e


@router.get("/settings/models")
async def anthropic_models(request: Request):
    """The models that the current Anthropic key can use."""
    key = request.app.state.settings.anthropic_api_key
    if not key:
        return []
    import anthropic

    try:
        async with anthropic.AsyncAnthropic(api_key=key, timeout=15, max_retries=1) as client:
            page = await client.models.list(limit=100)
    except anthropic.AnthropicError:
        return []  # the screen still shows the current model
    return [{"id": m.id, "label": m.display_name} for m in page.data]


@router.get("/tracker")
def tracker_status(request: Request):
    """Whether the task tracker answers. Null if none is set."""
    url = request.app.state.settings.tracker_url
    if not url:
        return None
    try:
        Tracker(url).check()
    except TrackerError as e:
        return {"connected": False, "error": str(e)}
    return {"connected": True, "error": None}


@router.post("/google/connect")
async def google_connect(body: dict, request: Request):
    # Google only sends "Desktop app" sign-ins back to localhost. The address isn't checked: in Docker it's never ours.
    if not opened_at_localhost(request.scope):
        raise HTTPException(422, "To connect Google, open http://localhost on the computer this runs on.")
    port = request.url.port or 80
    try:
        return {"url": request.app.state.google.start(body, f"http://localhost:{port}/api/google/callback")}
    except GoogleSignInError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/google/callback")
def google_callback(request: Request, state: str = "", code: str = "", error: str = ""):
    google = request.app.state.google
    if google.finish(state, code, error):
        request.app.state.activity.add("google", ok=google.error is None, detail=google.error or "connected")
    return RedirectResponse("/#settings/connections", status_code=303)


@router.delete("/google")
def google_disconnect(request: Request):
    request.app.state.google.disconnect()
    request.app.state.activity.add("google", detail="disconnected")
    return _view(request)
