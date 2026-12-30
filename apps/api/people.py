"""Profiles: /api/people. See dhruv/profiles.py."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from apps.api.voice import without_voices
from dhruv.preferences import GEMINI
from dhruv.profiles import Profile, ProfileChanges, ProfileError
from dhruv.tracker import Tracker, TrackerError

router = APIRouter(prefix="/api/people")


def _check(changes: ProfileChanges, request: Request) -> None:
    online = any(v.startswith(GEMINI) for v in (changes.dhruv_voice, changes.jarvis_voice))
    if online and not request.app.state.settings.gemini_api_key:
        raise HTTPException(422, "Google's voices need a Gemini API key. Add it in Settings, under Voice.")


def _has_entries(url: str, name: str) -> bool:
    """In the activity tracker. If it can't be asked, assume so."""
    if not url:
        return False
    try:
        return name.casefold() in {owner.casefold() for owner in Tracker(url).owners()}
    except TrackerError:
        return True


def _view(profile: Profile, state) -> dict:
    chats = len(state.repository.list_conversations(profile.project, limit=None))
    return profile.model_dump() | {
        "chats": chats,
        "voice_known": any(p.id == profile.id for p in state.voice.people.all()),
    }


@router.get("")
def everyone(request: Request) -> list[dict]:
    state = request.app.state
    return [_view(p, state) for p in state.profiles.all()]


@router.post("", status_code=201)
def add(body: ProfileChanges, request: Request) -> dict:
    _check(body, request)
    state = request.app.state
    try:
        profile = state.profiles.add(body)
    except ProfileError as e:
        raise HTTPException(422, str(e)) from e
    if state.voice.needs_other_ears():
        state.voice.start()
    return _view(profile, state)


@router.patch("/{person_id}")
def change(person_id: str, body: ProfileChanges, request: Request) -> dict:
    _check(body, request)
    state = request.app.state
    old = state.profiles.get(person_id)
    renamed = old and body.name and body.name != old.name
    if renamed and not (body.tracker_name or old.tracker_name) and _has_entries(state.settings.tracker_url, old.name):
        body.tracker_name = old.name  # or a new name would lose the entries they have
    try:
        profile = state.profiles.change(person_id, body)
    except ProfileError as e:
        raise HTTPException(422, str(e)) from e
    if profile is None:
        raise HTTPException(404, "That profile no longer exists")
    if "name" in body.model_fields_set:
        state.voice.people.rename(person_id, profile.name)
    if state.voice.needs_other_ears():
        state.voice.start()
    return _view(profile, state)


@router.delete("/{person_id}", status_code=204)
def remove(person_id: str, request: Request):
    """With everything that is only theirs: chats, reminders and the voice."""
    state = request.app.state
    profile = state.profiles.get(person_id)
    if profile is None:
        raise HTTPException(404, "That profile no longer exists")
    state.repository.delete_project(profile.project)
    state.reminders.delete_of(person_id)
    if state.voice.people.forget(person_id):
        without_voices(state)
    state.profiles.remove(person_id)
