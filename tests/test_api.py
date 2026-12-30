import os
import re
from datetime import UTC, datetime, timedelta
from typing import get_args
from urllib.parse import parse_qs, urlsplit

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from starlette.websockets import WebSocketDisconnect

from apps.api.main import WEB, create_app, mirror_tracker
from dhruv.agent.orchestrator import MOODS
from dhruv.briefing import SCOPES
from dhruv.config import REPO_ROOT, Settings
from dhruv.models.provider import ModelProviderError, ModelResponse
from dhruv.preferences import Preferences
from dhruv.storage.models import Reminder
from dhruv.voice import gemini_speech

TOKEN = "a-long-enough-token"


class EchoProvider:
    name = "echo"

    async def generate(self, messages):
        if messages[-1].content == "prompt":
            return ModelResponse(content=messages[0].content, model="m", provider="echo")
        if messages[-1].content == "fail":
            raise ModelProviderError("model is down")
        if messages[-1].content == "thanks":
            return ModelResponse(content="[Happy] Any time!", model="m", provider="echo")
        return ModelResponse(content=f"echo {messages[-1].content}", model="m", provider="echo")


@pytest.fixture
def connect(tmp_path):
    clients = []

    def make(token="", host="localhost", address="127.0.0.1"):
        settings = Settings(_env_file=None, db_path=str(tmp_path / "t.db"), dhruv_access_token=token)
        app = create_app(settings, provider=EchoProvider(), load_voice=False)
        client = TestClient(app, base_url=f"http://{host}", client=(address, 1), follow_redirects=False)
        client.__enter__()
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)


# ---- access ------------------------------------------------------------


@pytest.mark.parametrize("host, address", [("localhost", "192.168.1.9"), ("evil.example", "127.0.0.1")])
def test_without_a_token_only_this_machine_may_connect(connect, host, address):
    assert connect().get("/api/reminders").status_code == 200
    assert connect(host=host, address=address).get("/api/reminders").status_code == 403


def test_with_a_token_you_must_sign_in(connect):
    client = connect(TOKEN, host="nuc.local", address="192.168.1.9")
    assert client.get("/api/conversations").status_code == 401
    assert client.get("/", headers={"accept": "text/html"}).headers["location"] == "/login"
    assert client.get("/login").status_code == 200
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/api/voice/listen"):
        pass
    assert client.post("/api/login", json={"token": "wrong"}).status_code == 401
    signed_in = client.post("/api/login", json={"token": TOKEN})
    cookie = signed_in.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and TOKEN not in cookie
    assert client.get("/api/conversations").status_code == 200


def test_bearer_token_works_for_the_terminal_client(connect):
    client = connect(TOKEN, address="192.168.1.9")
    assert client.get("/api/reminders", headers={"authorization": f"Bearer {TOKEN}"}).status_code == 200
    assert client.get("/api/reminders", headers={"authorization": "Bearer nope"}).status_code == 401


def test_other_websites_are_refused(connect):
    client = connect()
    assert client.post("/api/chat", json={"text": "x"}, headers={"origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/chat", json={"text": "x"}, headers={"origin": "http://localhost"}).status_code == 200


def test_short_tokens_are_refused():
    with pytest.raises(ValueError, match="at least 16"):
        Settings(_env_file=None, dhruv_access_token="short")


# ---- chat --------------------------------------------------------------


def test_chat_is_saved_searchable_and_deletable(connect):
    client = connect()
    reply = client.post("/api/chat", json={"text": "about pineapples"}).json()
    assert reply["reply"] == "echo about pineapples"
    url = f"/api/conversations/{reply['conversation_id']}"
    assert [m["role"] for m in client.get(url).json()["messages"]] == ["user", "assistant"]
    assert client.get("/api/search", params={"q": "pineapples"}).json()
    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404
    assert client.get("/api/search", params={"q": "pineapples"}).json() == []
    with client.app.state.repository.db.session() as s:
        assert s.execute(text("SELECT count(*) FROM messages_fts")).scalar() == 0


def test_mood_is_shown_on_the_face_and_not_in_the_text(connect):
    client = connect()
    thanks = client.post("/api/chat", json={"text": "thanks"}).json()
    assert (thanks["reply"], thanks["mood"]) == ("Any time!", "happy")
    saved = client.get(f"/api/conversations/{thanks['conversation_id']}").json()["messages"]
    assert saved[-1]["content"] == "Any time!"
    assert client.post("/api/chat", json={"text": "[1] is a footnote"}).json()["mood"] == "neutral"


def test_every_mood_has_a_face():
    faces = (WEB / "js" / "faces.js").read_text(encoding="utf-8")
    drawn = faces[faces.index("const MOODS") : faces.index("export class Face")]
    assert all(f"  {mood}: {{" in drawn for mood in MOODS)


def test_a_failing_model_gives_a_readable_error(connect):
    response = connect().post("/api/chat", json={"text": "fail"})
    assert (response.status_code, response.json()["detail"]) == (502, "model is down")


def test_briefing_is_not_saved(connect, monkeypatch):
    async def briefing(provider, assistant, tracker_url, **about):
        return "Stand-up at nine"

    monkeypatch.setattr("apps.api.main.create_briefing", briefing)
    monkeypatch.setattr("apps.api.main.build_plain_provider", lambda settings: None)
    client = connect()
    assert client.post("/api/chat", json={"text": "Good morning, Dhruv"}).json()["reply"] == "Stand-up at nine"
    assert client.get("/api/conversations").json() == []


# ---- reminders ---------------------------------------------------------


def test_a_reminder_is_announced_once_and_only_when_due(connect):
    client = connect()
    soon = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    created = client.post("/api/reminders", json={"text": "Call Ann", "due_at": soon}).json()
    assert datetime.fromisoformat(created["due_at"]) == datetime.fromisoformat(soon)
    claim = f"/api/reminders/{created['id']}/claim"
    assert client.post(claim).json() is False
    with client.app.state.repository.db.session() as s:
        s.get(Reminder, created["id"]).due_at = datetime.now(UTC) - timedelta(minutes=1)
    assert [client.post(claim).json() for _ in range(2)] == [True, False]
    assert client.delete(f"/api/reminders/{created['id']}").status_code == 204
    assert client.get("/api/reminders").json() == []


@pytest.mark.parametrize(
    "body", [{"text": "x", "due_at": "2020-01-01T00:00Z"}, {"text": " ", "due_at": "2099-01-01T00:00Z"}]
)
def test_invalid_reminders_are_refused(connect, body):
    assert connect().post("/api/reminders", json=body).status_code == 422


# ---- pages -------------------------------------------------------------


def test_page_status_and_voice_errors(connect):
    client = connect()
    page = client.get("/")
    assert page.status_code == 200 and "default-src 'self'" in page.headers["content-security-policy"]
    assert client.get("/api/status").json()["voice"] == "loading"
    assert client.post("/api/voice/speak", json={"text": "hi"}).status_code == 503
    with client.websocket_connect("ws://localhost/api/voice/listen") as socket:
        assert socket.receive_json()["type"] == "error"


# ---- activity log ------------------------------------------------------


def test_activity_log(connect):
    client = connect()
    chat = client.post("/api/chat", json={"text": "about pineapples", "spoken": True}).json()["conversation_id"]
    client.post("/api/chat", json={"text": "fail"})
    client.put("/api/settings", json={"tts_speed": 1.1})
    log = client.get("/api/activity").json()
    settings, failed, asked, started = log["entries"]
    assert (settings["kind"], settings["detail"]) == ("settings", "tts_speed")
    assert (failed["ok"], failed["detail"]) == (False, "model is down")
    assert (asked["text"], asked["spoken"], asked["conversation_id"]) == ("about pineapples", True, chat)
    assert started["kind"] == "started"
    totals = log["totals"]
    assert [totals[k] for k in ("today", "week", "questions", "spoken", "failed")] == [2, 2, 2, 1, 1]
    client.delete(f"/api/conversations/{chat}")
    assert "pineapples" not in client.get("/api/activity").text
    assert client.delete("/api/activity").status_code == 204
    assert client.get("/api/activity").json()["entries"] == []


def test_the_activity_log_never_holds_keys(connect, monkeypatch):
    monkeypatch.setattr(gemini_speech, "check_key", lambda key: None)
    client = connect()
    client.put("/api/settings", json={"gemini_api_key": "very-secret-key-1234"})
    log = client.get("/api/activity").text
    assert "gemini_api_key" in log and "secret-key" not in log


# ---- settings ----------------------------------------------------------


def saved_file(client):
    return client.get("/api/settings").json()["file"]


def test_settings_apply_at_once_and_survive_a_restart(connect):
    client = connect()
    changed = client.put("/api/settings", json={"jarvis_voice": "bf_emma", "tts_speed": 1.2}).json()
    assert (changed["values"]["jarvis_voice"], changed["values"]["tts_speed"]) == ("bf_emma", 1.2)
    assert client.app.state.settings.jarvis_voice == "bf_emma"
    assert connect().get("/api/settings").json()["values"]["jarvis_voice"] == "bf_emma"


@pytest.mark.parametrize("bad", [
    {"dhruv_voice": "bm_george"},  # can't speak Hindi
    {"jarvis_voice": "nobody"}, {"assistant": "alexa"}, {"tts_speed": 9}, {"db_path": "/tmp/x"},
    {"dhruv_access_token": "short"}, {"ollama_base_url": "file:///etc/passwd"}, {"allow_devices": True},
    {"anthropic_model": ""}, {"dhruv_voice": "gemini:Gacrux"},  # no key
])  # fmt: skip
def test_bad_settings_are_refused(connect, bad):
    client = connect()
    before = client.get("/api/settings").json()
    assert client.put("/api/settings", json=bad).status_code == 422
    assert client.get("/api/settings").json() == before
    assert not os.path.exists(before["file"])


def test_keys_are_never_shown(connect, monkeypatch):
    monkeypatch.setattr(gemini_speech, "check_key", lambda key: None)
    client = connect()
    answer = client.put("/api/settings", json={"gemini_api_key": "very-secret-key-1234"})
    assert answer.json()["secrets"]["gemini_api_key"] == "\u20261234"
    assert "very-secret" not in answer.text + client.get("/api/settings").text
    if os.name == "posix":
        assert os.stat(saved_file(client)).st_mode & 0o777 == 0o600


def test_a_key_that_google_refuses_is_not_saved(connect, monkeypatch):
    def refuse(key):
        raise gemini_speech.GeminiSpeechError("Google does not accept the Gemini API key.")

    monkeypatch.setattr(gemini_speech, "check_key", refuse)
    client = connect()
    assert "does not accept" in client.put("/api/settings", json={"gemini_api_key": "wrong"}).json()["detail"]
    assert client.get("/api/settings").json()["secrets"]["gemini_api_key"] is None


def test_a_model_that_cannot_start_is_not_saved(connect, monkeypatch):
    def fail(settings, tools):
        raise ModelProviderError("no key")

    monkeypatch.setattr("apps.api.settings.build_provider", fail)
    client = connect()
    assert client.put("/api/settings", json={"model_provider": "openai"}).status_code == 422
    assert client.get("/api/settings").json()["values"]["model_provider"] == "auto"
    assert client.post("/api/chat", json={"text": "hi"}).json()["reply"] == "echo hi"


def test_setting_a_token_keeps_you_signed_in_and_locks_others_out(connect):
    client = connect()
    assert client.put("/api/settings", json={"dhruv_access_token": TOKEN}).status_code == 200
    assert client.get("/api/settings").status_code == 200
    client.cookies.clear()
    assert client.get("/api/settings").status_code == 401
    assert client.put("/api/settings", json={"dhruv_access_token": ""}).status_code == 401


def test_only_this_machine_can_remove_the_token(connect):
    away = connect(TOKEN, host="nuc.local", address="192.168.1.9")
    away.headers["authorization"] = f"Bearer {TOKEN}"
    assert away.put("/api/settings", json={"dhruv_access_token": ""}).status_code == 422
    here = connect(TOKEN)
    here.headers["authorization"] = f"Bearer {TOKEN}"
    assert here.put("/api/settings", json={"dhruv_access_token": ""}).status_code == 200


# ---- the two assistants ------------------------------------------------


def test_switching_the_assistant_changes_name_and_language(connect):
    client = connect()
    client.app.state.voice.start = lambda: None  # would load the speech models
    for assistant, name, language in (("dhruv", "Dhruv", "Hindi"), ("jarvis", "Jarvis", "English")):
        assert client.put("/api/settings", json={"assistant": assistant}).status_code == 200
        assert client.get("/healthz").json()["name"] == name
        prompt = client.post("/api/chat", json={"text": "prompt"}).json()["reply"]
        assert f"You are {name}," in prompt and f"Reply in {language}" in prompt


def test_google_voice_falls_back_to_an_offline_one(connect, monkeypatch):
    used = []

    class OfflineVoice:
        def synthesize(self, text, voice, speed):
            used.append(voice)
            return b"RIFF offline"

    client = connect()
    voice, settings = client.app.state.voice, client.app.state.settings
    voice.tts, voice.status = OfflineVoice(), "ready"
    settings.dhruv_voice, settings.gemini_api_key = "gemini:Gacrux", "key"
    monkeypatch.setattr(gemini_speech, "synthesize", lambda text, name, key: b"RIFF " + name.encode())
    online = client.post("/api/voice/speak", json={"text": "नमस्ते"})
    assert (online.content, used) == (b"RIFF Gacrux", []) and "x-voice-problem" not in online.headers

    def fail(*args):
        raise gemini_speech.GeminiSpeechError("Google's voice can't be reached.")

    monkeypatch.setattr(gemini_speech, "synthesize", fail)
    offline = client.post("/api/voice/speak", json={"text": "नमस्ते"})
    assert (offline.content, used) == (b"RIFF offline", ["hm_omega"])
    assert "can't be reached" in offline.headers["x-voice-problem"]


# ---- Google sign-in ----------------------------------------------------

CLIENT_FILE = {"installed": {"client_id": "id", "client_secret": "secret"}}


@pytest.fixture
def google(connect, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path / "home"))
    tokens = {"access_token": "a", "refresh_token": "r", "scope": " ".join(SCOPES)}
    monkeypatch.setattr("openjarvis.connectors.oauth.exchange_google_token", lambda **k: tokens)
    client = connect()
    client.tokens = tokens
    return client


def begin(client):
    url = client.post("/api/google/connect", json=CLIENT_FILE).json()["url"]
    query = parse_qs(urlsplit(url).query)
    assert query["scope"][0].split() == SCOPES
    return query["state"][0]


def google_state(client):
    return client.get("/api/settings").json()["google"]


def test_google_can_be_connected_and_disconnected(google):
    state = begin(google)
    back = google.get("/api/google/callback", params={"state": state, "code": "c"})
    assert back.headers["location"] == "/#settings/connections"
    assert google_state(google)["connected"] is True
    assert google.delete("/api/google").json()["google"]["connected"] is False


def test_forged_and_failed_google_answers_do_not_connect(google):
    state = begin(google)
    google.get("/api/google/callback", params={"state": "forged", "code": "c"})
    assert google_state(google) == {"connected": False, "error": None, "can_connect": True}
    google.get("/api/google/callback", params={"state": state, "error": "access_denied"})
    assert "cancelled" in google_state(google)["error"]
    google.get("/api/google/callback", params={"state": state, "code": "again"})  # used up
    assert google_state(google)["connected"] is False
    google.tokens["scope"] = SCOPES[0]
    google.get("/api/google/callback", params={"state": begin(google), "code": "c"})
    assert "both" in google_state(google)["error"] and not google_state(google)["connected"]


def test_google_connects_only_from_this_machine_with_the_right_file(connect, google):
    assert google.post("/api/google/connect", json={"web": {}}).status_code == 422
    away = connect(TOKEN, host="nuc.local", address="192.168.1.9")
    away.headers["authorization"] = f"Bearer {TOKEN}"
    assert away.post("/api/google/connect", json=CLIENT_FILE).status_code == 422
    docker = connect(TOKEN, address="172.17.0.1")
    docker.headers["authorization"] = f"Bearer {TOKEN}"
    assert docker.post("/api/google/connect", json=CLIENT_FILE).status_code == 200


def test_swag_from_when_it_was_a_switch():
    for old, new in ((True, "auto"), (False, "none"), ("christmas", "christmas")):
        assert Preferences.model_validate({"swag": old}).swag == new


def test_every_swag_in_the_list_can_be_saved():
    page = (REPO_ROOT / "apps/web/js/swag.js").read_text(encoding="utf-8")
    listed = re.findall(r'\["(\w+)", "', page.split("const SWAGS")[1].split("];")[0])
    assert set(listed) == set(get_args(Preferences.model_fields["swag"].annotation))


def test_instant_commands_only_when_switched_on(connect):
    client = connect()
    ask = lambda text: client.post("/api/chat", json={"text": text}).json()
    assert ask("set a timer for 5 minutes")["reply"] == "echo set a timer for 5 minutes"
    assert client.get("/api/reminders").json() == []
    client.put("/api/settings", json={"instant_commands": True, "assistant": "jarvis"})
    done = ask("set a timer for 5 minutes")
    assert (done["provider"], done["reply"], done["tools_used"]) == ("instant", "Timer set for 5 minutes.", ["timer"])
    assert client.get("/api/reminders").json()[0]["text"] == "Timer: 5 minutes"
    assert ask("volume 40")["volume"] == "40" and ask("hello")["provider"] == "echo"
    assert len(client.get("/api/conversations").json()) == 2  # those for the model
    assert "instant" in [e["detail"] for e in client.get("/api/activity").json()["entries"]]


def test_voice_id_needs_a_voice(connect):
    client = connect()
    refused = client.put("/api/settings", json={"voice_id": True})
    assert refused.status_code == 422 and "Teach me" in refused.json()["detail"]
    engine, one = client.app.state.voice, np.array([1, 0], np.float32)
    person = engine.people.learn("Ann", [one] * 3)
    assert client.get("/api/voice/people").json() == [{"id": person.id, "name": "Ann"}]  # and not the voice itself
    assert client.put("/api/settings", json={"voice_id": True}).status_code == 200 and engine.voices()
    client.put("/api/settings", json={"voice_guests": True})
    assert client.app.state.settings.voice_guests and engine.voices()
    assert client.delete(f"/api/voice/people/{person.id}").status_code == 204
    assert client.get("/api/settings").json()["values"]["voice_id"] is False  # or nobody would be answered
    assert client.delete(f"/api/voice/people/{person.id}").status_code == 404


def test_due_tracker_entries_become_reminders(tmp_path, monkeypatch):
    settings = Settings(_env_file=None, db_path=str(tmp_path / "t.db"), tracker_url="http://t")
    now = datetime.now()
    due = [("task:1:x:", "Rent is due", None, now - timedelta(minutes=1))]
    monkeypatch.setattr("apps.api.main.due_items", lambda *_: due)
    with TestClient(
        create_app(settings, provider=EchoProvider(), load_voice=False),
        base_url="http://localhost",
        client=("127.0.0.1", 1),
    ) as c:
        mirror = lambda: mirror_tracker(c.app.state, datetime.now())
        mirror()
        mirror()
        (first,) = c.get("/api/reminders").json()
        assert first["text"] == "Rent is due" and c.post(f"/api/reminders/{first['id']}/claim").json()
        assert c.delete(f"/api/reminders/{first['id']}").status_code == 204
        mirror()
        assert c.get("/api/reminders").json() == []  # dismissed, and it stays that way
        due[:] = [("task:2:x:", "Bins", None, now + timedelta(hours=1))]
        mirror()
        assert [r["text"] for r in c.get("/api/reminders").json()] == ["Bins"]
        due.clear()  # done in the tracker before its time
        mirror()
        assert c.get("/api/reminders").json() == []
