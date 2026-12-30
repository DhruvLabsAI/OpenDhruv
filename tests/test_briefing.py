import asyncio
import json
from datetime import datetime

import httpx
import pytest

from dhruv import briefing
from dhruv.agent.router import build_plain_provider
from dhruv.assistants import ASSISTANTS
from dhruv.config import Settings
from dhruv.models.provider import ModelResponse
from dhruv.voice.text_to_speech import speakable

JARVIS = ASSISTANTS["jarvis"]
NOW = datetime(2026, 12, 28, 8, 0).astimezone()


def event(title, start, end, **extra):
    at = lambda hm: {"dateTime": datetime.fromisoformat(hm).astimezone().isoformat()}
    return {"summary": title, "start": at(start), "end": at(end), **extra}


class RecordingProvider:
    async def generate(self, messages):
        self.prompt = messages[-1].content
        return ModelResponse(content="summary", model="m", provider="p")


@pytest.fixture
def google(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    path = tmp_path / "connectors" / "google.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"access_token": "t"}))
    requests = []
    standup = event("Standup", "2026-12-28T09:30", "2026-12-28T09:45", location="Room 1")
    replies = {
        "/users/me/calendarList": {"items": [
            {"id": "a#b@x", "selected": True}, {"id": "team", "selected": True}, {"id": "hidden"}]},
        "/calendars/a%23b%40x/events": {"items": [
            {"summary": "Trip", "start": {"date": "2026-12-27"}, "end": {"date": "2026-12-30"}},
            standup,
            event("Dentist", "2026-12-29T10:00", "2026-12-29T11:00"),
            event("Skipped", "2026-12-28T12:00", "2026-12-28T13:00",
                  attendees=[{"self": True, "responseStatus": "declined"}])]},
        "/calendars/team/events": {"items": [standup]},
        "/users/me/messages": {"messages": [{"id": "1"}]},
        "/users/me/messages/1": {"snippet": "Can&#39;t make it", "payload": {"headers": [
            {"name": "From", "value": "Ann"}, {"name": "Subject", "value": "Lunch"}]}},
    }

    def get(url, params, headers, timeout):
        requests.append((url, params))
        request = httpx.Request("GET", url)
        for suffix, body in replies.items():
            if url.endswith(suffix):
                return httpx.Response(200, json=body, request=request)
        return httpx.Response(404, request=request)

    monkeypatch.setattr(httpx, "get", get)
    return path, requests, monkeypatch


def test_collects_calendar_and_mail(google):
    provider = RecordingProvider()
    assert asyncio.run(briefing.create_briefing(provider, JARVIS, now=NOW)) == "summary"
    lines = [l for l in provider.prompt.splitlines() if l.startswith("- ")]
    assert lines == [
        "- today 09:30-09:45: Standup at Room 1",
        "- today all day: Trip",
        "- tomorrow 10:00-11:00: Dentist",
        "- From Ann: Lunch | Can't make it",
    ]
    message_params = [p for url, p in google[1] if url.endswith("/messages/1")]
    assert message_params[0]["format"] == "metadata"


def test_not_connected_and_refused_are_explained(google):
    path, _, monkeypatch = google
    refuse = lambda url, **k: httpx.Response(403, request=httpx.Request("GET", url))
    monkeypatch.setattr(httpx, "get", refuse)
    with pytest.raises(briefing.BriefingError, match="403"):
        asyncio.run(briefing.create_briefing(RecordingProvider(), JARVIS, now=NOW))
    path.unlink()
    with pytest.raises(briefing.BriefingError, match="not connected"):
        asyncio.run(briefing.create_briefing(RecordingProvider(), JARVIS, now=NOW))


def test_with_only_the_tracker_connected(google, monkeypatch):
    google[0].unlink()
    monkeypatch.setattr(briefing.tracker, "for_briefing", lambda url, now, viewer: "TASKS: pay the bill")
    provider = RecordingProvider()
    asyncio.run(briefing.create_briefing(provider, JARVIS, "http://t", NOW))
    assert "pay the bill" in provider.prompt and "CALENDAR" not in provider.prompt


def test_expired_sign_in_is_explained(google):
    google[2].setattr(httpx, "get", lambda url, **k: httpx.Response(401, request=httpx.Request("GET", url)))
    with pytest.raises(briefing.BriefingError, match="expired"):
        asyncio.run(briefing.create_briefing(RecordingProvider(), JARVIS, now=NOW))


def test_only_read_only_scopes():
    assert all(scope.endswith(".readonly") for scope in briefing.SCOPES)


@pytest.mark.parametrize("choice", ["auto", "openjarvis"])
def test_briefing_model_has_no_tools(choice):
    settings = Settings(_env_file=None, model_provider=choice, anthropic_api_key="x")
    assert build_plain_provider(settings).name == "anthropic"


@pytest.mark.parametrize("text, expected", [
    ("Good morning, Dhruv!", True), ("Hey Dhruv, brief me please.", True), ("What's my briefing?", True),
    ("Good morning Jarvis", True), ("सुप्रभात ध्रुव!", True), ("मेरी आज की ब्रीफिंग सुनाओ", True), ("सुप्रभात का मतलब क्या है?", False),
    ("good morning in French?", False), ("write a briefing about solar power", False), ("", False)])
def test_request_detection(text, expected):
    assert briefing.is_briefing_request(text) is expected


@pytest.mark.parametrize("markdown, spoken", [
    ("15 x 12 = **180**", "15 x 12 = 180"),
    ("# Title\n- a [link](https://x.y/z)", "Title\na link"),
    ("2 * 3 * 4 and snake_case", "2 * 3 * 4 and snake_case"),
    ("a\n```py\nx=1\n```", "a\n (code shown on screen)")])
def test_speakable(markdown, spoken):
    assert speakable(markdown) == spoken
